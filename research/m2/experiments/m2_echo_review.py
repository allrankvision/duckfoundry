"""Compare periodic DISARM policies in the local accelerated rt02 fixture.

Only apply the echo check to periodic sends. Terminal DISARM must bypass
the heartbeat gate even if a prior command remains outstanding.
"""

import argparse
import csv
import json
import sys
from pathlib import Path

if __package__:
    from . import m2_stream_review as stream
else:
    import m2_stream_review as stream

host = stream.host
require = stream.require


def compare(rows, ticks, gated):
    # Reconstruct the command echo at publication from control takes, never
    # from receive callbacks (an overwritten command has no echo).
    echo = {}
    current = 0
    for _, seq, sample, _, batch, command, _, _, _ in ticks:
        if batch:
            require(command > current, "take regression")
            current = command
        require(seq not in echo, "duplicate tick")
        echo[seq] = (sample, current)
    sent = early = previous = 0
    for r in rows:
        if r.outcome != host.SENT:
            continue
        require(r.command == previous + 1 and r.source in echo, "dispatch order")
        sample, shown = echo[r.source]
        require(r.sample_us == sample and shown <= previous, "echo source")
        early += shown != previous
        previous = r.command
        sent += 3000 <= r.source <= 3063
    require(not gated or not early, "dispatch before echo")
    require(0 < sent <= 32, "window slots")
    return {"unused_slots": 32 - sent, "before_echo_total": early}


def check_batches(raw):
    """Rebuild the pending slot in file order for the short single-thread fixture.

    The last callback wins. A stop consumes its entire batch at the next
    take. MCU times here are local and unwrapped within the short trace.
    """
    pending = 0
    last_us = 0
    command = source = received = 0
    wait = None
    for kind, *fields in csv.reader(raw.decode().splitlines()):
        if kind not in ("rx", "tick", "stop"):
            continue
        require(wait is None, "event after stop")
        require(len(fields) == {"rx": 4, "tick": 9, "stop": 3}[kind], "MCU event width")
        values = tuple(map(int, fields))
        require(all(0 <= value <= 0xFFFFFFFF for value in values), "MCU event range")
        now = values[0]
        require(now >= last_us, "MCU event order")
        last_us = now
        if kind == "rx":
            require(not pending or source, "callback after terminal command")
            received, command, source, before = values
            require(before == pending, "callback pending count")
            pending += 1
        elif kind == "tick":
            _, _, sample, check, batch, taken, stamp, _, _ = values
            require(now <= sample <= check, "control clock order")
            last_us = check
            require(not pending or source, "terminal skipped by tick")
            expected = (pending, command, source) if pending else (0, 0, 0)
            require((batch, taken, stamp) == expected, "callback batch mismatch")
            pending = 0
        else:
            _, taken, batch = values
            require(
                pending and not source and (taken, batch) == (command, pending),
                "terminal batch mismatch",
            )
            wait = now - received
    require(wait is not None, "missing terminal take")
    return wait


def check_spacing(rows, log, policy):
    """Bind the simulated stall and outer worker returns to M2H2 send events.

    The normal decision gate remains active. The stop bypasses this worker.
    Times below use the host clock only, never MCU receive timestamps.
    """
    require(
        type(log) is dict
        and set(log) == {"policy", "delay_ms", "pause", "returns"}
        and policy in ("decision", "return")
        and log["policy"] == policy,
        "spacing policy",
    )
    delay, pause, ends = log["delay_ms"], log["pause"], log["returns"]
    require(
        type(delay) is int
        and delay in (0, 24, 36)
        and type(pause) is list
        and len(pause) == 3
        and type(ends) is list
        and all(type(x) is int and x >= 0 for x in pause + ends),
        "spacing fields",
    )
    sent = [r for r in rows if r.outcome == host.SENT]
    require(len(ends) == len(sent), "return count")
    due = 0
    for r in rows:
        if r.kind != host.TX:
            continue
        require(r.attempt >= due, "early dispatch attempt")
        if r.outcome == host.SENT:
            end = ends[r.command - 1] if 1 <= r.command <= len(ends) else 0
            require(end >= r.release_hi, "early worker return")
            due = end + (14_000_000 if policy == "return" else 0)
    seq, start, finish = pause
    pos = next((i for i, r in enumerate(sent) if 3032 <= r.source <= 3063), None)
    require(pos is not None and pos + 1 < len(sent), "missing periodic pause")
    hit, following = sent[pos : pos + 2]
    require(
        hit.source == seq
        and hit.begin <= start <= finish <= hit.end
        and finish - start >= delay * 1000000,
        "unbound pause",
    )
    return {
        "spacing": policy,
        "notify_delay_ms": delay,
        "held_ns": finish - start,
        "paused_source": seq,
        "paused_command": hit.command,
        "next_source": following.source,
        "next_after_return_ns": following.begin - ends[pos],
    }


def paused_take(spacing, events, matched):
    """Use only MCU times to locate the first batch consuming the paused send."""
    cmd = spacing["paused_command"]
    (hit,) = [r for r in matched if r["command"] == cmd]
    (receipt,) = [r for r in events["rx"] if r[1] == cmd]
    rx, _, sample, _ = receipt
    require(
        hit["source"] == spacing["paused_source"]
        and rx - sample == hit["mcu_rx_age_us"],
        "paused receipt",
    )
    previous = prior_take = None
    for take, seq, _, check, batch, chosen, source, _, active in events["tick"]:
        if batch and chosen - batch < cmd <= chosen:
            require(
                active
                and previous is not None
                and prior_take <= rx <= take
                and hit["overwritten"] == (cmd != chosen)
                and hit["tick"] == (seq if cmd == chosen else None),
                "paused batch",
            )
            return {
                "consume_tick": seq,
                "after_previous_take_us": rx - prior_take,
                "chosen": chosen,
                "batch": batch,
                "old_us": check - previous,
                "new_us": check - source,
            }
        if batch:
            previous = source
        prior_take = take
    raise ValueError("paused command not consumed")


def check_prewrite(rows, log, policy, writes, matched):
    """Bind one delayed admission to the lock record and the actual socket bytes."""
    require(
        type(log) is dict
        and set(log)
        == {"policy", "delay_ms", "source", "decision", "start", "check", "rejected"}
        and policy in ("observe", "recheck")
        and log["policy"] == policy
        and all(
            type(log[k]) is int
            for k in ("delay_ms", "source", "decision", "start", "check")
        )
        and log["delay_ms"] in (0, 24, 36, 65, 80),
        "prewrite schema",
    )
    start, check = log["start"], log["check"]
    (r,) = [x for x in rows if x.kind == host.TX and x.point == log["decision"]]
    age = check - r.rx_ns
    rejected = policy == "recheck" and age >= 75_000_000
    require(
        3032 <= r.source <= 3063
        and r.source == log["source"]
        and r.gate <= r.point <= start <= check <= r.release_lo
        and 0 <= r.point - r.rx_ns < 75_000_000
        and check - start >= log["delay_ms"] * 1_000_000
        and log["rejected"] is rejected
        and r.outcome == (host.REJECTED if rejected else host.SENT),
        "prewrite decision",
    )
    sent = [x for x in rows if x.outcome == host.SENT]
    following = next((x for x in sent if x.ordinal > r.ordinal), None)
    require(following and following.source > r.source, "missing recovery")
    hits = [x for x in matched if x["host_order"] == r.ordinal]
    first = end = mcu = overwritten = None
    if rejected:
        require(
            not (hits or r.command or r.begin or r.end)
            and all(x.source != r.source for x in sent),
            "rejected send",
        )
    else:
        (hit,) = hits
        _, first, _, end = writes[r.command]
        require(
            check <= r.begin <= first <= end <= r.end
            and hit["command"] == r.command
            and hit["source"] == r.source,
            "prewrite send",
        )
        mcu, overwritten = hit["mcu_rx_age_us"], hit["overwritten"]
    return {
        "prewrite": policy,
        "delay_ms": log["delay_ms"],
        "held_ns": check - start,
        "paused_source": r.source,
        "paused_command": r.command,
        "next_source": following.source,
        "rejected": rejected,
        "host_decision_age_ns": r.point - r.rx_ns,
        "recheck_age_ns": age,
        "check_to_send_ns": None if rejected else r.begin - check,
        "begin_to_first_ns": None if rejected else first - r.begin,
        "first_to_end_ns": None if rejected else end - first,
        "write_age_ns": None if rejected else first - r.rx_ns,
        "mcu_rx_age_us": mcu,
        "overwritten_hit": overwritten,
    }


def measure(files, data, events, matched):
    stream.clock_checks(
        data, events, files["pace.log"].decode(), files["router.log"].decode()
    )
    (summary,) = events["summary"]
    old, new = stream.ages(events["tick"], summary)
    require(
        [
            (seq, cmd)
            for _, seq, _, _, batch, cmd, _, _, active in events["tick"]
            if active and 3000 <= seq <= 3063 and batch
        ]
        == [(r["tick"], r["command"]) for r in matched if not r["overwritten"]],
        "adoption mismatch",
    )
    require(len(new) == sum(not r["overwritten"] for r in matched), "adoption count")
    raw = files["host.bin"]
    rows = host.decode(raw)
    stop = host.Stop(*host.FOOT.unpack_from(raw, len(raw) - host.FOOT.size))
    sends = [(r.command, r.sample_us) for r in rows if r.outcome == host.SENT]
    require(
        [(c, s) for _, c, s, _ in events["rx"]] == [*sends, (stop.command, 0)],
        "terminal route",
    )
    (taken,) = events["stop"]
    rx, c, _, pending = events["rx"][-1]
    require(taken[0] >= rx and taken[1:] == (c, pending + 1), "terminal take")
    gated = data.get("echo_gate", False)
    require(type(gated) is bool, "echo gate mode")
    spacing = {}
    if "spacing" in data:
        spacing = check_spacing(
            rows, json.loads(files["spacing.json"]), data["spacing"]
        )
        spacing.update(paused_take(spacing, events, matched))
    if "prewrite" in data:
        if __package__:
            from . import m2_socket_trace as socket
        else:
            import m2_socket_trace as socket
        writes = socket.decode(
            files["socket.json"], (r for r in rows if r.outcome == host.SENT), stop
        )
        spacing = check_prewrite(
            rows, json.loads(files["prewrite.json"]), data["prewrite"], writes, matched
        )
        if not spacing["rejected"]:
            spacing.update(paused_take(spacing, events, matched))
        else:
            spacing.update(dict.fromkeys(("consume_tick", "after_previous_take_us", "chosen", "batch", "old_us", "new_us")))
    return dict(
        **spacing,
        **compare(rows, events["tick"], gated),
        terminal_wait_us=check_batches(files["mcu.csv"]),
        gate=gated,
        hold=data["stall_ms"],
        method=data["method"],
        adopted=len(new),
        overwritten=sum(r["overwritten"] for r in matched),
        expired=sum(t >= 75000 for t in old),
        incoming_expired=sum(t >= 75000 for t in new),
        previous_max_us=max(old),
        incoming_max_us=max(new),
        terminal_pending=pending,
    )


def review(folder, *, inputs=None):
    data = json.loads((folder / "read.json").read_bytes())
    require(
        data.get("router_pair") is True
        and data["status"] == "complete"
        and data["trace_ok"]
        and data["pacer_exit"] == 0,
        "capture",
    )
    files = stream.capture_files(folder, data)
    if __package__:
        from . import m2_router_pair as pair
    else:
        import m2_router_pair as pair
    result = pair.simulation(files, data, compare_echo=True)
    if inputs is not None:
        inputs.update(files=files, joint=json.loads(files["joint.json"])["join"])
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folders", nargs="+", type=Path)
    results = [dict(trial=str(d), **review(d)) for d in parser.parse_args().folders]
    fields = list(dict.fromkeys(k for result in results for k in result))
    writer = csv.DictWriter(sys.stdout, fieldnames=fields)
    writer.writeheader()
    writer.writerows(results)
