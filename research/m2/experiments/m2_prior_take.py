"""Retrospective bounds on the last take before an expired source (M2T1).

A take precedes sampling, and host RX follows sampling. Use later RX only
for offline scoring. Do not subtract the origins of the two clocks, infer a
wire receipt, or use this report to change freshness or scheduling policy.
"""
import json
from bisect import bisect_right
from itertools import pairwise

from m2_dispatch_window import Timeline
from m2_historical_lineage import PINS, analyze, require


def bound(rows, first, rate, slack_ns=5000):
    """Minimum host ns / MCU us over at most 0.5 s, no clock discontinuity.

    Slack covers host stamp uncertainty and MCU quantization together.
    Returns the upper bound and the frame witnessing it.
    """
    require(type(rate) is int and 0 < rate <= 1000 and type(slack_ns) is int
            and slack_ns >= 0 and type(first) is int and 0 <= first < len(rows),
            "clock assumptions")
    start = rows[first]
    best = start[16] + slack_ns, start[0]
    for i in range(first + 1, len(rows)):
        row = rows[i]
        require(row[1] > rows[i - 1][1], "MCU discontinuity")
        delta = row[1] - start[1]
        if delta > 500000:
            break
        best = min(best, (row[16] - delta * rate + slack_ns, row[0]))
    return best


def review(rows, tx, words, pauses):
    report = analyze(rows, tx, words)
    require(all(r[16] <= r[17] for r in rows)
            and all(a[1] < b[1] for a, b in pairwise(rows)), "clock order")
    index = {r[0]: i for i, r in enumerate(rows)}
    sent = {t[0]: t for t in tx}
    require(len(sent) == len(tx), "duplicate TX")
    require(all(a <= b for a, b in pauses)
            and all(x[1] <= y[0] for x, y in pairwise(pauses)), "GC interval order")
    ends = [b for a, b in pauses]
    overlaps = {}
    low = rows[index[words[5] - 1]][3]
    for seq in range(low + 1, words[7] + 1):
        cmd = sent[seq]
        lock = rows[index[cmd[1]]][17]
        require(lock <= cmd[5], "publication after dispatch")
        i = bisect_right(ends, lock)
        while i < len(pauses) and pauses[i][0] < cmd[5] and lock < cmd[5]:
            a, b = pauses[i]
            if a < b:
                overlaps.setdefault(seq, []).append([a - cmd[5], b - cmd[5]])
            i += 1
    for row in rows:
        if words[5] <= row[0] <= words[6] and row[4] == 0:
            require(sent[row[3]][5] <= row[16], "echo before dispatch")
    details = []
    for event in report["expired"]:
        tick = event["tick"]
        prior = index[tick - 1]
        cmd = sent[event["next"]]
        src = rows[index[cmd[1]]]
        require(src[17] <= cmd[5], "source not published at dispatch")
        item = dict(tick=tick, command=cmd[0], source=cmd[1],
                    skipped=event["next_skipped"],
                    prior_command=event["old"],
                    gc_relative_to_dispatch_ns=overlaps.get(cmd[0], []),
                    after_prior_rx_ns=cmd[5] - rows[prior][16],
                    locked_to_dispatch_ns=cmd[5] - src[17])
        for rate in (900, 990):
            upper, witness = bound(rows, prior, rate)
            item[str(rate)] = dict(witness=witness,
                                   source_locked_minus_upper_ns=src[17] - upper,
                                   dispatch_minus_upper_ns=cmd[5] - upper)
        details.append(item)
    return dict(gc_overlapping_commands=sorted(overlaps), visible=report["direct"], skipped=report["skip"],
                inferred=len(report["inferred"]), expired=details)


def audit(name):
    timeline = Timeline(name)
    return review(timeline.rows, list(timeline.tx.values()), timeline.words, timeline.pauses)


if __name__ == "__main__":
    print(json.dumps({name: audit(name) for name in PINS}, indent=2))
