"""Independent opportunities in frozen cooperative DISARM replays, no I/O to hardware."""
import csv
import hashlib
import json
import tempfile
from collections import Counter
from pathlib import Path

import m2_handoff_review as handoff

replay = handoff.replay
require = replay.require
INDEX = Path("runs/m2-goal-p1observed-20261221/final.jsonl")
DIGEST = "98b85f6cd13c2ac425f5307b218f80e06487e7e8f914623970ee74a767fa4ff6"


def phases(sample, check, period=1000, cost=0):
    """Count integer phases where a whole hypothetical poll fits in (sample, check]."""
    require(0 <= sample <= check and period > 0 and cost >= 0, "poll clock")
    return min(period, max(0, check - sample - cost))


def review(exe, record):
    inputs = {}
    replay.stream.review(Path(record["folder"]), inputs=inputs)
    first, rows, _ = replay.verified_batches(inputs)
    result, events = handoff.sweep(exe, first, rows)
    require(list(result) == record["baseline"], "different termination")
    require([list(e[:4]) for e in events] == [e[:4] for e in record["events"]],
            "different handoff")
    progress = {}
    pause = None
    read_only = False
    for row in csv.reader(inputs["files"]["mcu.csv"].decode().splitlines()):
        if row[0] == "rx_only":
            read_only = True
        if row[0] == "trigger":
            start, _, until = map(int, row[1:])
            if until > start:
                pause = (start, until)
        if row[0] != "progress":
            continue
        at, tick, channel, attempt, count, *_ = map(int, row[1:])
        if channel == 0 and attempt == 1:
            require(tick not in progress, "duplicate snapshot")
            progress[tick] = (at, count)
    out = []
    for tick, check, edge, _, _ in events:
        _, _, sample, end, _ = rows[tick - 3000]
        require(check == end and sample <= check < edge, "check order")
        # The first report snapshot is AFTER check. It must never grant
        # permission to an earlier launch. It counts TX polls as well.
        stamp = progress.get(tick)
        if stamp is not None:
            require(stamp[0] >= check, "early report")
        prev = progress.get(tick - 1)
        delta = stamp[1] - prev[1] if stamp and prev else None
        stalled = None
        if prev and stamp and pause and pause[0] <= prev[0] <= stamp[0] < pause[1]:
            stalled = "rx_paused" if read_only else "link_paused"
        out.append([tick, sample, check, edge, delta, stalled])
    return out


def audit():
    raw = INDEX.read_bytes()
    require(hashlib.sha256(raw).hexdigest() == DIGEST, "changed index")
    groups = {}
    with tempfile.TemporaryDirectory() as tmp:
        exe = Path(tmp) / "replay"
        replay.build(exe)
        for line in raw.splitlines():
            record = json.loads(line)
            name = record["folder"]
            require(name not in groups, "duplicate batch")
            groups[name] = review(exe, record)
    all_rows = [r for rows in groups.values() for r in rows]
    gaps = Counter(check - sample for _, sample, check, _, _, _ in all_rows)
    totals = {
        "batches": len(groups), "events": len(all_rows),
        "gap_us": dict(sorted(gaps.items())),
        "positive_report_delta": sum(bool(r[4] and r[4] > 0) for r in all_rows),
        "unknown_report_delta": sum(r[4] is None for r in all_rows),
        "fits_by_cost_us": {cost: sum(phases(r[1], r[2], cost=cost) for r in all_rows)
                            for cost in (0, 1, 10, 100)},
        "paused_pairs": {
            key: [r[4] for r in all_rows if r[5] == key]
            for key in ("rx_paused", "link_paused")
        },
        "phase_cases": len(all_rows) * 1000,
    }
    return {"hardware_clearance": False, "groups": groups, "totals": totals}


if __name__ == "__main__":
    print(json.dumps(audit(), indent=2))
