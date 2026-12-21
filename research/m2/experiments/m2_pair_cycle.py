"""Offline pair scheduling trial, joining Link ordinals to callbacks and MCU takes."""

import csv
import json
import sys
from pathlib import Path

if __package__:
    from . import m2_stream_review as stream
else:
    import m2_stream_review as stream

require = stream.require


def inspect(files, data, events, groups, matched, paths):
    mode = data.get("pair_policy")
    require(
        mode in ("original", "split")
        and events["pair_policy"] == [(int(mode == "split"),)]
        and data.get("tail_policy") == "separate"
        and data.get("pause_report") in (153, 154)
        and data.get("diagnostic_slot") == 150
        and not data.get("full_tail"),
        "pair schedule",
    )
    records = events["pair_split"]
    winners = {}
    for row in events["try"]:
        a = stream.Attempt(*row)
        if a.channel == 6:
            require(a.size == 263 and a.reason in (0, 3), "pair write")
            winners[a.seq] = a
    require(
        records
        and [(s, ok) for s, ok, _ in records]
        == [(i, int(not a.reason)) for i, a in winners.items()]
        and all(
            0 <= used <= ok and (not used or mode == "split") for _, ok, used in records
        ),
        "pair allocation",
    )
    sent = [s for s, ok, _ in records if ok]
    payloads = [
        (s.to_bytes(4, "little") + bytes((s + j) % 256 for j in range(4, 248))).hex()
        for s in sent
    ]
    require(data.get("pair_callbacks") == payloads, "pair payload")
    ends = {s: end for s, _, _, end in data["handlers"]}
    times = [t for t, name, n in data["aux"] if name == "duck_pair" and n == 248]
    require(
        len(times) == len(sent)
        and all(s in ends and ends[s] <= t for s, t in zip(sent, times, strict=True)),
        "pair callback order",
    )
    frames, acks = stream.pair_frames(files["pace.log"].decode().splitlines())
    for s, ok, used in records:
        if not ok:
            continue
        a = winners[s]
        pos = a.acknowledged + a.queued - 2
        expected = [256, 13, 256] if used else [256, 6, 256, 7]
        require(
            pos >= 0
            and [f.size for f in frames[pos : pos + len(expected)]] == expected,
            "pair wire boundaries",
        )
        if used:
            require(
                a.index == 1
                and a.sent == 0
                and a.room == 512
                and a.queued == 2
                and a.credit >= 4,
                "pair precondition",
            )
    target = [r for r in records if 3000 <= r[0] <= 3063]
    require(len(target) == 1, "pair trial coverage")
    ((seq, ok, used),) = target
    state = groups[seq, 0][-1]
    first = groups[seq, 6][0]
    require(
        not state.reason
        and state.size == 262
        and state.end <= first.start
        and state.acknowledged + state.queued + 2 == first.acknowledged + first.queued
        and seq == data["trigger_seq"] + 153 - data["pause_report"],
        "pair state predecessor",
    )
    timing = stream.tail_timing(files, data, events, groups, seq, pair_split=bool(used))
    host = stream.host
    rows = host.decode(files["host.bin"])
    late = [r for r in rows if r.kind == host.TX and r.unsafe == host.AFTER_STOP]
    require(
        [r.ordinal for r in late] == data["rejected_after_stop"]
        and all(r.outcome == host.REJECTED and not r.begin and not r.end for r in late),
        "post-stop write",
    )
    status = stream.diagnostic_followup(rows, matched, seq, True)
    path = [p for p in paths if p["source"] == seq]
    require(len(path) == int(status["followup_status"] == "taken"), "pair command")
    following = groups[seq + 1, 0][0]
    wire = files["pace.log"].decode().splitlines()
    ((epoch,),) = [tuple(map(int, r[1:])) for r in csv.reader(wire) if r[0] == "epoch"]
    ((_, zero),) = [
        tuple(map(int, r[1:]))
        for r in csv.reader(files["mcu.csv.ack"].decode().splitlines())
        if r[0] == "applied_count"
    ]
    t0, t1 = [
        zero + t * 1000 - epoch for t, i, *_ in events["tick"] if i in (3000, 3063)
    ]
    reverse = [
        stream.Frame(*map(int, r[2:]))
        for r in csv.reader(wire)
        if r[:2] == ["wire", stream.DOWN]
    ]
    standalone = sum(f.kind == 2 and t0 <= f.first_in < t1 for f in reverse)
    delay = data.get("last_wait_us")
    waits = fourth = rescued = 0
    if delay is not None:
        require(
            type(delay) is int
            and delay in (400, 1000)
            and mode == "original"
            and events["last_wait"] == [(delay,)]
            and data["case"] == "down",
            "retry fixture",
        )
        ((waits,),) = events["last_wait_calls"]
        main = [attempts for (_, ch), attempts in groups.items() if not ch]
        third = sum(len(g) >= 3 and g[2].reason == 3 for g in main)
        fourth = sum(len(g) == 4 for g in main)
        rescued = sum(len(g) == 4 and not g[-1].reason for g in main)
        require(
            fourth <= waits <= third
            and all(len(g) <= 4 for g in main)
            and all(g[3].start - g[2].end >= delay - 1 for g in main if len(g) == 4),
            "last retry counts or duration",
        )
    else:
        require(
            not any(k in events for k in ("last_wait", "last_wait_calls")),
            "unmarked retry",
        )
    wire_ns = applied_ns = step = None
    if following.reason == 3:
        # The simulator's steady_clock origin is shared with the pacer.
        # Only the first cumulative ACK advancing this particular snapshot counts.
        pending = following.acknowledged
        applied = [
            tuple(map(int, r[1:]))
            for r in csv.reader(files["mcu.csv.ack"].decode().splitlines())
            if r[0] == "applied" and int(r[1]) > pending
        ]
        require(following.queued and applied and pending < len(acks), "no matching ACK")
        through, step, stamp = applied[0]
        start = zero + following.start * 1000
        wire_ns = epoch + acks[pending].last_out - start
        applied_ns = stamp - start
        require(
            through - step == pending
            and through % 256 == acks[pending].ack
            and applied_ns >= max(0, wire_ns),
            "ambiguous confirmation",
        )
    ack_lag = None
    ack_type = None
    if ok:
        last = winners[seq].acknowledged + winners[seq].queued + (0 if used else 1)
        require(last < len(acks), "missing pair ACK")
        ack_lag = acks[last].first_in - frames[last].last_out
        ack_type = acks[last].kind
    return {
        "pair_policy": mode,
        "pair_seq": seq,
        "pair_ok": ok,
        "pair_split": used,
        "pair_all": sum(r[2] for r in records),
        "pair_delivered": len(sent),
        "pair_to_ack_ns": ack_lag,
        "pair_ack_kind": ack_type,
        "standalone_acks": standalone,
        "last_wait_us": delay,
        "wait_calls": waits,
        "fourth": fourth,
        "rescued": rescued,
        "first_ack_wire_ns": wire_ns,
        "first_ack_applied_ns": applied_ns,
        "first_ack_width": step,
        "final_try_us": groups[seq + 1, 0][-1].start - following.start,
        "next_attempts": len(groups[seq + 1, 0]),
        "pair_callback_ns": timing["sample_to_callback_ns"],
        "pair_send_ns": timing["sample_to_send_ns"],
        "pair_command": status["followup_status"],
        "pair_age_us": status["followup_age_us"],
        "pair_phase": path[0]["phase"] if path else None,
        "pair_next_room": following.room,
        "pair_next_queued": following.queued,
        "pair_next_credit": following.credit,
        "pair_next_ok": not groups[seq + 1, 0][-1].reason,
        "pair_stop_rejections": len(late),
    }


def review_batch(root):
    rows = []

    end = 0
    for batch, trigger, hold, cases in [
        ("even65", 3032, 65, ["baseline", "down"]),
        ("odd65", 3033, 65, ["baseline", "down"]),
        ("even12", 3032, 12, ["down"]),
        ("fast65", 3032, 65, ["baseline", "down"]),
        ("fast12", 3032, 12, ["down"]),
        ("check12", 3032, 12, ["down"]),
        ("check13", 3032, 13, ["down"]),
        ("check65", 3032, 65, ["down"]),
    ]:
        names = (1000, 400) if batch.startswith("check") else ("original", "split")
        for idx, policies in enumerate((names, names[::-1]), 1):
            for case in cases:
                for rate in (1000000, 2000000):
                    for mode in policies:
                        folder = root / batch / f"{idx}-{mode}" / f"{rate}-{case}"
                        result = stream.review(folder)
                        data = json.loads((folder / "read.json").read_bytes())
                        c = data["clocks"]
                        require(
                            end < c["start"] < c["stop"] < c["returned"]
                            and data["trigger_seq"] == trigger
                            and result["case"] == case
                            and (result["last_wait_us"] or result["pair_policy"])
                            == mode
                            and result["rate"] == rate
                            and result["pause_report"] == 153
                            and result["hold"] == (0 if case == "baseline" else hold)
                            and result["hardware_clearance"] is False,
                            "pair cycle order",
                        )
                        end = c["returned"]
                        rows.append(dict(batch=batch, rotation=idx, **result))
    return rows


def main(root):
    rows = review_batch(root)
    writer = csv.DictWriter(sys.stdout, fieldnames=list(rows[0]))
    writer.writeheader()
    writer.writerows(rows)


if __name__ == "__main__":
    main(Path(sys.argv[1]))
