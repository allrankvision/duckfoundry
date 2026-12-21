"""Offline DISARM clock candidate and a conditional, fixed-timing replay.

Enforce the 14 ms guard after notification has returned. This bounds call-start
separation even when a worker is preempted between deciding and calling. The
cost is a longer wait for some packets. Never use it to re-stamp motion.
"""

import argparse
import json
import time
from bisect import bisect_right
from itertools import pairwise
from pathlib import Path

from m2_rt_host import IdleClock
from m2_shadow_review import dist, require, unpack

GAP = 14_000_000


class CompletionClock(IdleClock):
    """Experimental, single-consumer only. Neither measured build contains this."""

    def dispatch(self, requested):
        slot = self.slot
        wait = super().dispatch(requested)
        if slot != self.slot:
            self.next_ns = time.monotonic_ns() + GAP
        return wait


def replay(rx, tx):
    """Shift measured attempts no earlier. Re-select under fixed callback stamps.

    Keep measured call durations, use zero extra wake-up cost, do not insert a
    missing attempt, and refuse to catch up. Detect shifted calls that would
    overlap callback stamps. No extrapolation to actual control or MCU latency.
    """
    stamps = [r.ns for r in rx]
    require(
        len(rx) > 1 and all(b > a for a, b in pairwise(stamps)), "unordered feedback"
    )
    require(tx and all(a.end <= b.begin for a, b in pairwise(tx)), "unordered sends")
    due = 0
    last = None
    starts = []
    waits = []
    changes = []
    delayed = []
    lost = []
    conflicts = []
    for t in tx:
        require(t.mode == 0 and t.begin <= t.end, "unexpected packet")
        if t.source < 3000:
            due = t.end + GAP
            continue
        if t.source >= 183000:
            break
        now = max(due, t.begin)
        index = bisect_right(stamps, now) - 1
        require(index >= 0 and index + 1 < len(stamps), "missing tape guard")
        fb = rx[index]
        if (
            (last is not None and fb.seq // 2 <= last)
            or fb.seq >= 183000
            or not 0 <= now - fb.rx_ns < 75000000
        ):
            lost.append(t.seq)
            continue
        if t.source != fb.seq:
            changes.append([t.seq, t.source, fb.seq])
        end = now + t.end - t.begin
        if stamps[index + 1] <= end:
            conflicts.append(t.seq)
        last = fb.seq // 2
        due = end + GAP
        starts.append(now)
        waits.append(now - t.begin)
        if now > t.begin:
            delayed.append([t.seq, now - t.begin])
    require(len(starts) > 1, "empty evaluation")
    require(
        all(b - a >= GAP for a, b in pairwise(starts)), "late worker released early"
    )
    return {
        "sends": len(starts),
        "waited": sum(x > 0 for x in waits),
        "wait_us": dist(x // 1000 for x in waits),
        "max_wait_ns": max(waits),
        "minimum_gap_ns": min(b - a for a, b in pairwise(starts)),
        "maximum_gap_ns": max(b - a for a, b in pairwise(starts)),
        "delayed_ns": delayed,
        "changed_sources": changes,
        "lost_commands": lost,
        "conflicting_callback_stamps": conflicts,
        "hardware_clearance": False,
    }


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("folder", type=Path)
    a, b, _ = unpack(ap.parse_args().folder)
    print(json.dumps(replay(a, b), indent=2))
