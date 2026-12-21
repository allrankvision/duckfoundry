"""Pair the short host-only relay, pacer and peer. No device clock inference."""

import csv
from bisect import bisect_left, bisect_right
from collections import defaultdict

if __package__:
    from .m2_host_timing import require
else:
    from m2_host_timing import require


def records(blob, names):
    out = defaultdict(list)
    for row in csv.reader(blob.decode().splitlines()):
        if not row:
            continue
        key, *values = row
        if key in names:
            if key == "returned":
                require(values.pop() == "true", "incomplete relay write")
            out[key].append(tuple(map(int, values)))
    return out


def drain_path(blob, incoming, outgoing):
    """One local Go session, 8 x 256 B. Read may split or join DATA."""
    go = records(blob, {"draincount", "ingress", "drain"})
    if not go:  # older fixtures contain no buffer observations
        return None
    reads, stages = go["drain"], go["ingress"]
    require(
        go["draincount"] == [(len(incoming), len(reads))]
        and len(stages) == len(incoming),
        "drain coverage",
    )
    prefix = [0]
    consumed = [0]
    times = []
    for i, (ordinal, at, received, size, left) in enumerate(reads, 1):
        require(
            ordinal == i
            and 1 <= received <= len(incoming)
            and (i == 1 or received >= reads[i - 2][2])
            and incoming[received - 1][2] <= at
            and (received == len(incoming) or at <= incoming[received][2])
            and size > 0
            and 0 <= left <= 2048,
            "drain order",
        )
        times.append(at)
        consumed.append(consumed[-1] + size)
    require(times == sorted(times), "drain clock")
    result = []
    prior_read = prior_accept = pos = 0
    for i, ((_, size, accepted), (ordinal, read, decode, lock, buffered)) in enumerate(
        zip(incoming, stages, strict=True), 1
    ):
        require(
            ordinal == i
            and prior_read <= read <= decode <= lock <= accepted
            and prior_accept <= decode
            and 0 < size <= 256,
            "ingress order",
        )
        prior_read, prior_accept = read, accepted
        prefix.append(prefix[-1] + size)
        require(buffered == prefix[-1] - consumed[pos] <= 2048, "receive buffer")
        while pos < len(reads) and reads[pos][2] == i:
            require(reads[pos][4] == prefix[-1] - consumed[pos + 1], "drain balance")
            pos += 1
        end = bisect_left(consumed, prefix[-1])
        result.append(
            {
                "go_read_to_decode_ns": decode - read,
                "go_lock_wait_ns": lock - decode,
                "go_locked_to_accept_ns": accepted - lock,
                "go_buffered_bytes": buffered,
                "go_accept_to_drain_ns": times[end - 1] - accepted
                if end <= len(times)
                else None,
            }
        )
    # At equal clock readings accept every causally possible read boundary.
    upto = 0
    for _, _, ack, credit, _, created, *_ in outgoing:
        upto += (ack - upto) % 256
        require(upto <= len(incoming), "drain ack prefix")
        require(
            any(
                (j == 0 or reads[j - 1][2] <= upto)
                and (j == len(reads) or reads[j][2] >= upto)
                and (2048 - prefix[upto] + consumed[j]) // 256 == credit
                for j in range(
                    bisect_left(times, created), bisect_right(times, created) + 1
                )
            ),
            "advertised credit",
        )
    return result


def align(files, segments, confirmed, attempts, *, pause_ms=0):
    """Use the already validated unwrapped Link stream from pair_frames.

    The two C++ processes share host steady_clock. The Go clock has its own
    epoch. Bound its offset by all receive/write causal edges, allowing 0.1%
    relative rate error and no clock jumps. Never subtract raw Go timestamps.
    """
    go = records(files["router.log"], {"ackcount", "accepted", "returned", "ack_pause"})
    peer = records(files["mcu.csv.ack"], {"applied_count", "applied"})
    wire = records(files["pace.log"], {"epoch", "endbyte"})
    ((origin,),) = wire["epoch"]
    ((count, zero),) = peer["applied_count"]
    incoming = go["accepted"]
    outgoing = go["returned"]
    require(
        go["ackcount"] == [(len(incoming), len(outgoing))]
        and len(incoming) == len(segments)
        and incoming
        and outgoing,
        "relay coverage",
    )
    require(
        origin > 0 and zero > 0 and count == len(peer["applied"]) and count > 0,
        "peer ACK coverage",
    )
    reverse = [
        tuple(map(int, r[2:]))
        for r in csv.reader(files["pace.log"].decode().splitlines())
        if r[:2] == ["wire", "to_cpp"] and r[6] in ("1", "2")
    ]
    require(
        len(reverse) == len(outgoing) == len(wire["endbyte"]), "return path coverage"
    )
    if pause_ms:
        ((pos, begin, end),) = go["ack_pause"]
        require(
            0 <= pos < len(outgoing)
            and outgoing[pos][5] <= begin <= end <= outgoing[pos][6]
            and end - begin >= pause_ms * 1000000,
            "write pulse",
        )
    else:
        require(not go["ack_pause"], "unexpected ACK pulse")
    seen = []
    for f, (seq, size, t) in zip(segments, incoming, strict=True):
        require(
            (f.seq, f.size) == (seq, size) and t >= 0 and (not seen or seen[-1] <= t),
            "Go receive order",
        )
        seen.append(t)
    drains = drain_path(files["router.log"], incoming, outgoing)
    anchor = seen[len(seen) // 2]

    def error(t):
        return (abs(t - anchor) + 999) // 1000 + 1

    low = max(f.first_out - t - error(t) for f, t in zip(segments, seen, strict=True))
    high = min(
        frame[0] - r[6] + error(r[6])
        for frame, r in zip(reverse, outgoing, strict=True)
    )
    require(low <= high, "inconsistent causal clocks")
    prior = base = 0
    pairs = []
    for frame, back, (begin, end) in zip(
        reverse, outgoing, wire["endbyte"], strict=True
    ):
        _kind, seq, ack, _credit, size, created, write, done = back
        require(
            tuple(frame[4:]) == back[:5] and prior <= created <= write <= done,
            "Go ACK order",
        )
        require(frame[2] <= begin <= end == frame[3], "last byte interval")
        prior = done
        upto = base + (ack - base) % 256
        require(
            bisect_left(seen, created) <= upto <= bisect_right(seen, created),
            "wrong cumulative ACK",
        )
        if upto == base:
            continue
        require(
            upto <= len(confirmed)
            and all(tuple(f) == frame for f in confirmed[base:upto]),
            "unmatched prefix",
        )
        pairs.append((upto, upto - base, created, write, frame[0], begin, end))
        base = upto
    require(base == len(confirmed) and count <= len(pairs), "missing return frames")
    # Teardown may leave a suffix in flight. The entire measured window must
    # still be covered. Never silently match a missing ACK to the next one.
    timeline = []
    applied = []
    for (total, n, t), (upto, width, created, write, arrival, begin, end) in zip(
        peer["applied"], pairs[:count], strict=True
    ):
        require(
            (total, n) == (upto, width)
            and t >= max(zero, origin + begin)
            and (not applied or t >= applied[-1]),
            "different applied prefix",
        )
        applied.extend([t] * n)
        for index in range(total - n, total):
            f = segments[index]
            timeline.append(
                {
                    **(drains[index] if drains is not None else {}),
                    "segment": index + 1,
                    "ack_through": total,
                    "up_ns": f.last_out - f.first_in,
                    "up_start_ns": origin + f.first_out,
                    "go_created_max_ns": origin + created + high + error(created),
                    "go_write_min_ns": origin + write + low - error(write),
                    "go_accept_to_ack_ns": created - seen[index],
                    "go_ack_to_write_ns": write - created,
                    "write_to_pacer_min_ns": max(
                        0, arrival - write - high - error(write)
                    ),
                    "write_to_pacer_max_ns": arrival - write - low + error(write),
                    "return_min_ns": begin - arrival,
                    "return_max_ns": end - arrival,
                    "peer_min_ns": max(0, t - origin - end),
                    "peer_max_ns": t - origin - begin,
                    "applied_ns": t,
                    "entered_ns": origin + f.first_in,
                    "return_ns": origin + arrival,
                    "send_begin_ns": origin + begin,
                    "send_end_ns": origin + end,
                }
            )
    waiting = []
    for a in attempts:
        if not 3000 <= a.seq <= 3063:
            continue
        # The peer runs one cooperative loop, so link progress cannot
        # advance between attemptUs and its queue snapshot.
        start = zero + 1000 * a.start
        index = a.acknowledged
        require(
            0 <= a.sent <= a.queued <= 4 and 0 <= index <= len(applied), "queue bounds"
        )
        require(
            bisect_left(applied, start) <= index <= bisect_left(applied, start + 1000),
            "peer attempt counter",
        )
        require(index + a.sent <= len(timeline), "unobserved applied tail")
        if a.channel or not a.reason:
            continue
        row = {"seq": a.seq, "attempt": a.index, "queued": a.queued, "sent": a.sent}
        if not a.sent:
            row["stage"] = "not_sent" if a.queued else "no_queue"
        else:
            path = timeline[index]
            row.update(path)
            row["stage"] = (
                "pre_pacer"
                if start + 1000 <= path["entered_ns"]
                else "upstream"
                if path["entered_ns"] <= start and start + 1000 <= path["up_start_ns"]
                else "go_write"
                if path["go_created_max_ns"] <= start
                and start + 1000 <= path["go_write_min_ns"]
                else "before_return"
                if start + 1000 <= path["return_ns"]
                else "on_return"
                if path["return_ns"] <= start and start + 1000 <= path["send_begin_ns"]
                else "peer"
                if path["send_end_ns"] <= start
                else "overlap"
            )
        waiting.append(row)
    return {
        "accepted": len(seen),
        "confirmed": base,
        "processed": len(timeline),
        "clock_span_ns": high - low,
        "waiting": waiting,
        "segments": timeline,
    }
