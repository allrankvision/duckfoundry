"""Optimistic bound on independent DISARM scheduling given recorded RX lock times.

A feedback callback records ns under the same lock used to choose a source.
A decision using that source must be later than the event and earlier than
the next such event. Give it the entire interval, zero overhead, no other
tasks, and no minimum spacing constraint before the first slot. Actual usable
time can only be shorter for a fixed trace. This does not simulate the MCU.
"""

import argparse
import json
from itertools import pairwise
from pathlib import Path

from m2_rt_review import FIRST, STOP
from m2_shadow_review import require, unpack


def windows(rx, first=FIRST, stop=STOP):
    require(
        rx and rx[0].seq // 2 < first and rx[-1].seq // 2 >= stop, "missing clock guard"
    )
    bounds = [None] * (stop - first)
    for a, b in pairwise(rx):
        require(a.seq < b.seq and a.ns < b.ns, "ambiguous feedback order")
        slot = a.seq // 2
        if first <= slot < stop:
            i = slot - first
            start = bounds[i][0] if bounds[i] else a.ns
            bounds[i] = (start, b.ns)
    return bounds


def earliest(bounds, spacing_ns, first=FIRST):
    """Maximum count for ordered disjoint intervals under fixed spacing.

    By exchange, selecting the first feasible interval at its earliest time
    can replace any schedule's first choice without delaying later decisions.
    Ties due to coarse timestamps are allowed at both ends for optimism.
    """
    require(type(spacing_ns) is int and spacing_ns >= 0, "invalid spacing")
    due = None
    missing = []
    absent = []
    for j, row in enumerate(bounds, first):
        if row is None:
            absent.append(j)
            continue
        start, end = row
        decision = max(start, due) if due is not None else start
        if decision > end:
            missing.append({"slot": j, "short_by_ns": decision - end})
        else:
            due = decision + spacing_ns
    return {
        "min_missed": len(missing) + len(absent),
        "no_input": absent,
        "one_optimal_skip_set": missing,
    }


def analyze(folder):
    rx, _tx, _ = unpack(folder)
    spans = windows(rx)
    return {str(ms): earliest(spans, ms * 1000000) for ms in (0, 10, 12, 14)}


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("folder", type=Path)
    print(json.dumps(analyze(ap.parse_args().folder), indent=2))
