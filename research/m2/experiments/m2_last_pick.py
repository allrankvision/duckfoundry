"""Offline bracketing of host events at the last viable MCU selection tick.

Uses later anchors too. Never convert retrospective evidence to permission.
"""

import argparse
import json
import tempfile
from pathlib import Path

import m2_output_timer as timer

replay = timer.replay
require = replay.require
host = replay.stream.host


def interval(point, lower, upper, ppm):
    """Host ns per MCU us in 1000*(1 +/- ppm/1e6). No shared epoch.

    (host, MCU) lower anchors are sample -> submit, upper anchors are
    send entry -> receive. Allow 2 us per host stamp plus 1 MCU us.
    """
    require(type(ppm) is int and 0 <= ppm <= 100000 and lower and upper, "clock model")

    def floor(ns):
        return ns * 1000 // (1000000 + (ppm if ns >= 0 else -ppm))

    lo = max(t + floor(point - h - 4000) - 1 for h, t in lower)
    hi = min(t - floor(h - point - 4000) + 1 for h, t in upper)
    require(lo <= hi, "inconsistent anchors")
    return lo, hi


def locate(bounds, at):
    lo, hi = bounds
    require(lo <= hi, "interval")
    return "before" if hi < at else "after" if lo > at else "unknown"


def shift(rows, index, stamp):
    """Change only the next packet arrival. Never change its source or identity."""
    require(0 < index < len(rows) - 1, "tick range")
    start, pick, sample, check, batch = rows[index]
    future = rows[index + 1][-1]
    require(not batch and future, "occupied or missing")
    (rx, cmd, frame, source), *rest = future
    require(
        type(stamp) is int
        and max(rows[index - 1][3], source) < stamp <= rx
        and (stamp < pick or stamp > check),
        "ambiguous injection",
    )
    altered = list(rows)
    packet = (stamp, cmd, frame, source)
    if stamp < pick:
        altered[index] = (start, pick, sample, check, [packet])
    else:
        rest.insert(0, packet)
    altered[index + 1] = (*rows[index + 1][:4], rest)
    return altered


def review(exe, folder, *, inputs=None):
    verified = {} if inputs is None else inputs
    require(not verified, "nonempty capture destination")
    stats = replay.stream.review(folder, inputs=verified)
    first, rows, joint = replay.verified_batches(verified)
    (phase, tick, reason, _, _), events = timer.schedule(exe, first, rows)
    out = {
        "folder": str(folder),
        "reason": reason,
        "lost": stats["lost"],
        "hardware_clearance": False,
    }
    if reason != 6:
        return out
    last, check, edge = events[-1]
    pick = rows[last - 3000][1]
    commands = [p for row in rows[: last - 2999] for p in row[-1]]
    next_packets = [p for row in rows[last - 2999 :] for p in row[-1]]
    require(
        last == tick - 1
        and commands
        and next_packets
        and commands[-1][3] + 75000 == edge
        and pick <= check < edge,
        "no remote deadline",
    )
    rx, cmd, frame, sample = next_packets[0]
    require(
        pick <= rx and cmd == commands[-1][1] + 1 and sample > commands[-1][3],
        "wrong successor",
    )
    queue = (
        json.loads(verified["files"]["queue.json"])
        if verified["data"].get("queue_trace")
        else []
    )
    submitted = {r[1]: r for r in queue}
    require(
        len(submitted) == len(queue) and all(r[5] is True for r in queue), "submission"
    )
    published = {r.source: r for r in verified["rows"] if r.outcome == host.PUBLISHED}
    sent = {r.command: r for r in verified["rows"] if r.outcome == host.SENT}
    matches = {m["command"]: m for m in joint["matched"]}
    lower = [(r[3], r[2]) for r in queue]
    for seq, r in published.items():
        if 3000 <= seq <= 3063:
            require(rows[seq - 3000][2] == r.sample_us, "sample lineage")
            lower.append((r.rx_ns, r.sample_us))
    upper = []
    for row in rows:
        for stamp, num, src, us in row[-1]:
            tx = sent[num]
            require(
                tx.source == src
                and tx.sample_us == us
                and stamp - us == matches[num]["mcu_rx_age_us"],
                "command join",
            )
            # Full packet arrival requires at least the last write to have
            # started. Its return can race the receiver, so never use that
            # as an upper anchor.
            start = verified["writes"][num][2] if "writes" in verified else tx.begin
            upper.append((start, stamp))
    pub, tx = published[frame], sent[cmd]
    require(
        pub.sample_us == sample
        and pub.rx_ns <= pub.begin <= pub.end <= tx.point <= tx.begin,
        "feedback join",
    )
    out.update(
        last_tick=last,
        pick=pick,
        deadline=edge,
        phase=phase,
        prior=commands[-1][2],
        command=cmd,
        source=frame,
        sample=sample,
        rx=rx,
        overwritten=matches[cmd]["overwritten"],
        adopted_tick=matches[cmd]["tick"],
    )
    if rx < edge:
        index = last - 3000
        out["shifted"] = {}
        for tag, at in (
            ("before", pick - 1),
            ("before_start", rows[index][0] - 1),
            ("after", check + 1),
        ):
            altered = shift(rows, index, at)
            out["shifted"][tag] = [at, *replay.run_batches(exe, first, altered)]
    points = {
        "callback": pub.rx_ns,
        "publish_begin": pub.begin,
        "published": pub.end,
        "decision": tx.point,
        "send": tx.begin,
    }
    if "writes" in verified:
        _, first_write, final_write, returned = verified["writes"][cmd]
        points.update(
            first_write=first_write,
            final_write=final_write,
            returned=returned,
            notify_return=tx.end,
        )
        out["socket_ns"] = [tx.begin, first_write, final_write, returned, tx.end]
    if queue:
        q = submitted[frame]
        require(q[2] == sample and q[3] <= q[4] <= pub.rx_ns, "queue order")
        points.update(submit=q[3], handler=q[4])
    for ppm in (0, 10000, 50000):
        bounds = {k: interval(t, lower, upper, ppm) for k, t in points.items()}
        out[str(ppm)] = {
            "bounds": bounds,
            "pick": {k: locate(v, pick) for k, v in bounds.items()},
            "expiry": {k: locate(v, edge) for k, v in bounds.items()},
        }
    return out


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folders", type=Path, nargs="+")
    with tempfile.TemporaryDirectory() as tmp:
        exe = Path(tmp) / "probe"
        replay.build(exe)
        for folder in parser.parse_args().folders:
            print(json.dumps(review(exe, folder)), flush=True)
