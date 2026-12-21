"""Decode the full-run J1 page. Never infer actuator state or authorize motion."""
import hashlib
import uuid
import struct

if __package__:
    from . import m2_rx_reader as rx
else:
    import m2_rx_reader as rx

checked, elapsed, require = rx.checked, rx.elapsed, rx.require
STAMP = b"5d40faeb5651e0de9ffb54b7215212284d1c6a2e1478597db838a8abcc611214"
OFFSET, MAGIC, FIRST = 5396, 0x4D324A31, 3000
MASK = 0xFFFFFFFF


def signed(x):
    x &= MASK
    require(x != 1 << 31, "ambiguous clock")
    return x if x < 1 << 31 else x - (1 << 32)


def decode(words, boot, final, *, extra=None):
    w = checked(words)
    checked([final])
    require(len(w) == 40 and w[:2] == [MAGIC, FIRST] and type(boot) is bytes
            and len(set(boot)) > 1 and boot == struct.pack("<4I", *w[6:10]), "J1 identity")
    count, late, split, combined = w[2:6]
    require(FIRST + count - 1 == final and 0 <= late <= split <= combined <= count
            and count >= 3, "J1 coverage")
    rows, retained = {}, {}
    samples = dict(least_slack=w[10:20], longest_tail=w[20:30], latest_start=w[30:40])
    if extra is not None:
        samples["refusal_tick"] = checked(extra)
    for label, raw in samples.items():
        seq, deadline, start, read, sample, check, work, stats, finish, ready = raw
        require(FIRST <= seq <= final and retained.setdefault(seq, raw) == raw, "J1 tick")
        times = [elapsed(start, t) for t in (read, sample, check, work, stats, finish, ready)]
        wake = signed(start - deadline + 10000)
        slack = signed(deadline - ready)
        require(times == sorted(times) and wake > -10000 and
                wake + times[-1] < 1 << 31 and wake + times[-1] + slack == 10000,
                "J1 chronology")
        rows[label] = dict(seq=seq, deadline_us=deadline, start_us=start,
                           read_start_us=read, sample_us=sample, check_us=check,
                           work_end_us=work, stats_us=stats, finish_us=finish, ready_us=ready,
                           wake_us=wake, slack_us=slack, tail_us=elapsed(check, ready))
    for label, key, sign in (("least_slack", "slack_us", 1), ("longest_tail", "tail_us", -1),
                             ("latest_start", "wake_us", -1)):
        require(rows[label] == min(rows.values(), key=lambda x: (sign*x[key], x["seq"])),
                "J1 extrema")
    slack = rows["least_slack"]["slack_us"]
    for limit, n in ((0, late), (4820, split), (6010, combined)):
        hits = sum(signed(r[1]-r[9]) <= limit for r in retained.values())
        require(bool(n) == (slack <= limit) and hits <= n <= count-len(retained)+hits,
                "J1 counts")
    return dict(ticks=count, ready_at_or_after_deadline=late,
                at_most_4820_us=split, at_most_6010_us=combined,
                rows=rows, hardware_clearance=False)


def joint(words, boot, incident, timing, stages, refusal, transport, *, extra=None):
    """Join only on the MCU sequence, never on proximity to an extreme."""
    result = decode(words, boot, incident["final_tick"], extra=extra)
    extrema = result["rows"]
    by_seq = {row["seq"]: row for row in extrema.values()}
    if extra is not None:
        require(extrema["refusal_tick"]["seq"] == incident["first_refusal"], "J2 target")
        result["refusal_tick"] = extrema.pop("refusal_tick")
    checked_ticks = set()
    for tick in incident["rows"]:
        row = by_seq.get(tick.seq)
        if row is not None:
            require((row["start_us"], row["sample_us"], row["check_us"]) ==
                    (tick.start, tick.sample, tick.check), "J1 incident mismatch")
            checked_ticks.add(tick.seq)
    for page in (stages, refusal):
        for tick in page["rows"]:
            row = by_seq.get(tick["seq"])
            if row is not None:
                require(row["check_us"] == tick["check_us"]
                        and elapsed(tick["imu_us"], row["sample_us"]) == tick["age_us"]
                        and elapsed(row["read_start_us"], row["sample_us"])
                        == tick["receive_and_sample_us"], "J1 stage mismatch")
                checked_ticks.add(tick["seq"])
    for tick in timing["rows"].values():
        if tick is None:
            continue
        # K1 measures remaining time against the rescheduled deadline.
        slack = tick["remaining_us"] - 10000 * tick["skipped"]
        require(slack >= extrema["least_slack"]["slack_us"], "J1 omitted smaller slack")
        row = by_seq.get(tick["seq"])
        if row is not None:
            require(row["start_us"] == tick["start_us"]
                    and elapsed(row["start_us"], row["check_us"]) == tick["to_check_us"]
                    and elapsed(row["start_us"], row["finish_us"]) == tick["total_us"]
                    and signed(row["deadline_us"] - row["finish_us"]) == tick["slack_us"]
                    and row["slack_us"] == slack, "J1 scheduler mismatch")
            checked_ticks.add(tick["seq"])
    result["cross_checked_ticks"] = sorted(checked_ticks)
    target = incident["first_refusal"] or None
    require(target == refusal["refusal"] == (transport["seq"] or None), "J1 refusal mismatch")
    match = dict(seq=target, status="no_refusal" if target is None else "not_retained")
    result["first_refusal"] = match
    if target in by_seq:
        row = by_seq[target]
        attempts = transport["attempts"]
        require(attempts and attempts[-1]["reason"], "J1 missing refusal")
        # reportTask runs separately. Neither return nor retry has to precede ready.
        first, last = attempts[0]["start_us"], attempts[-1]["returned_us"]
        elapsed(row["work_end_us"], first)
        require(elapsed(row["check_us"], first) + elapsed(first, last)
                == elapsed(row["check_us"], last), "J1 send order")
        match.update(status="same_tick", extrema=[k for k, v in extrema.items() if v == row],
                     slack_us=row["slack_us"],
                     attempt_minus_ready_us=signed(first - row["ready_us"]),
                     return_minus_deadline_us=signed(last - row["deadline_us"]))
    return result


def decode_startup(request, reply):
    return rx.startup._decode(request, reply, STAMP)


def identify(raw):
    require(type(raw) is bytes and len(raw) == 212, "J1 startup")
    return decode_startup(raw[:20], raw[20:])


def record(bridge, path):
    return rx.startup._record(bridge, path, lambda b: rx.startup._read(b, decode_startup))


def trial_tag(raw, nonce):
    return uuid.UUID(bytes=identity(raw, nonce)[1])


def identity(raw, nonce):
    require(type(raw) is bytes and len(raw) == 212 and type(nonce) is bytes
            and len(nonce) == 16 and any(nonce), "J1 startup")
    boot = identify(raw)
    return boot, hashlib.sha256(b"M2Q1-trial" + raw + nonce).digest()[:16]


def read_frozen(span, *, binding, preflight, nonce, incident, session, reconnects, link_ids):
    boot, tag = identity(preflight, nonce)
    checked([session, reconnects])
    require(type(span.tag) is bytes and span.tag == tag and any(tag) and type(binding) is bytes
            and binding == b"M2I2"+tag+STAMP+boot, "J1 binding")
    layout = [(3239, 14), (rx.link.OFFSET, rx.link.WORDS), (rx.refusal.OFFSET, 40),
              (rx.OFFSET, 40), (OFFSET, 40)]
    def read(pos, size):
        values = checked(span(pos, size))
        require(len(values) == size and span.tag == tag, "J1 page")
        return values
    first = [read(*block) for block in layout]
    marker, ids, ref, page, budget = first
    require(marker[0] == 0x4D324231 and struct.pack("<4I", *marker[1:5]) == tag
            and marker[5:7] == [session, reconnects] and marker[8] == 2999 and marker[9]
            and marker[10] in (1000000, 2000000)
            and marker[10:] == [marker[10], marker[10], 0, 0], "J1 generation")
    rx.link.decode(ids, marker, startup=boot, link_ids=link_ids)
    for block, old in zip(reversed(layout), reversed(first)):
        require(read(*block) == old, "J1 unstable")
    return dict(words=tuple(budget), decoded=decode(budget, boot, incident["final_tick"]),
                rx=rx.decode(page, ref, boot, incident, session),
                reference=tuple(ref), rx_words=tuple(page))
