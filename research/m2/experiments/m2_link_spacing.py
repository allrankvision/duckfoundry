"""Align adjacent M2T1 calls and MCU echoes in verified historical DISARM windows."""
from bisect import bisect_left
from collections import Counter, defaultdict
from itertools import pairwise
import json

import m2_historical_lineage as history

require = history.require


def bucket(ns):
    require(ns >= 0, "call order")
    return "lt10" if ns < 10_000_000 else "10to14" if ns < 14_000_000 else "ge14"


def classify(left, right):
    """Each state is (command, source, sample, begin, end, status, take_tick)."""
    require(right[0] == left[0] + 1 and left[3] <= left[4] <= right[3] <= right[4],
            "adjacent calls")
    for row in (left, right):
        require(row[5] in ("inferred", "observed", "skipped")
                and (row[6] is None) == (row[5] == "skipped"), "bad status")
    if left[6] is None:
        require(right[6] is not None, "consecutive skips")
        return "left_skipped"
    if right[6] is None:
        return "right_skipped"
    require(left[6] < right[6], "take order")
    return "inferred_pair" if "inferred" in (left[5], right[5]) else "observed_pair"


def take_gap(a, b):
    """Bound elapsed MCU us. Each take lies in [sample - work, sample]."""
    elapsed = (b[1] - a[1]) % 2**32
    require(0 < elapsed < 2**31 and 0 < a[6] < 75000 and 0 < b[6] < 75000,
            "sample order")
    return max(0, elapsed - b[6] - 1), elapsed + a[6] + 1


def spread(ns, gap):
    """Conservative MCU us at ±5% host rate, ±2 us per host reading."""
    lo = max(0, (ns - 4000) // 1050)
    hi = (ns + 4000 + 949) // 950
    return max(0, gap[0] - hi), max(0, lo - gap[1])


def review(name):
    rx, tx, words = history.read_window(name)
    ledger = []
    verified = history.analyze(rx, tx, words, ledger.append)
    frames = {r[0]: r for r in rx}
    locks = [r[17] for r in rx]
    missed = {t[0]: t[4] for t in tx}
    gated = name in ("19-p0-rt", "19-p0-rt02")
    groups = defaultdict(Counter)
    changes, echo_steps, totals = Counter(), defaultdict(Counter), Counter()
    spread_counts = defaultdict(Counter)
    events = []
    closest = {}
    for x, y in pairwise(ledger):
        outcome = classify(x, y)
        ns = y[3] - x[3]
        key = bucket(ns)
        group = groups[key]
        group[outcome] += 1
        source_step = y[1] - x[1]
        changes[source_step] += 1
        dm = missed[y[0]] - missed[x[0]]
        require(dm >= 0, "loop counter regression")
        totals["loop_missed_delta"] += dm
        slot_gap = None
        if gated and 3000 <= x[1] < 183000 and 3000 <= y[1] < 183000:
            slot_gap = y[1] // 2 - x[1] // 2 - 1
            require(slot_gap >= 0, "gated slot reused")
            totals["interior_slots_missing"] += slot_gap
        gap = None
        if outcome == "observed_pair":
            echo_steps[key][y[6] - x[6]] += 1
            gap = take_gap(frames[x[6]], frames[y[6]])
        if outcome == "left_skipped":
            # If both commands were received in order and coalesced between
            # these picks, BOTH writes must fit inside this MCU interval.
            prev, curr = frames[y[6] - 1], frames[y[6]]
            require(prev[3] == x[0] - 1 and curr[3] == y[0], "jump mismatch")
            gap = take_gap(prev, curr)
            totals["skip_with_loop_increment"] += int(dm > 0)
            totals["skip_step_one"] += int(source_step == 1)
            totals["skip_repeat"] += int(not source_step)
        grow = shrink = None
        if gap:
            grow, shrink = spread(ns, gap)
            if outcome == "observed_pair":
                change = "longer" if grow else "shorter" if shrink else "unresolved"
                spread_counts[key][change] += 1
            else:
                # No lower bound on two writes within the same pick interval.
                grow = None
                totals["conditional_compression"] += int(shrink > 0)
        if source_step <= 0:
            totals["repeat" if source_step == 0 else "backward"] += 1
        interesting = (outcome != "observed_pair" or source_step <= 0 or dm or slot_gap)
        if not interesting and ns >= closest.get(outcome, {}).get("begin_gap_ns", 10**18):
            continue
        idx = bisect_left(locks, y[3])
        require(0 < idx < len(locks) and locks[idx] != y[3], "lock order")
        record = dict(commands=[x[0], y[0]], sources=[x[1], y[1]],
                      begin_gap_ns=ns, return_gap_ns=y[4] - x[4],
                      loop_missed_delta=dm, missing_slots=slot_gap,
                      last_locked_before_second=rx[idx-1][0],
                      stretch_floor_us=grow, compression_floor_us=shrink,
                      outcome=outcome, take_ticks=[x[6], y[6]],
                      observed_take_gap_us=gap if outcome == "observed_pair" else None,
                      jump_pick_gap_us=gap if outcome == "left_skipped" else None)
        if interesting:
            events.append(record)
        if ns < closest.get(outcome, {}).get("begin_gap_ns", 10**18):
            closest[outcome] = record
    require(sum(changes.values()) == verified["tx"] - 1
            and sum(c["left_skipped"] for c in groups.values()) == verified["skip"],
            "unpaired boundary")
    return dict(run=name, first_command=ledger[0][0], last_command=ledger[-1][0],
                first_source=ledger[0][1], last_source=ledger[-1][1],
                source_steps=changes, groups=groups, observed_tick_steps=echo_steps,
                observed_spread=spread_counts, totals=totals, closest=closest, events=events)


if __name__ == "__main__":
    print(json.dumps([review(name) for name in history.PINS], indent=2))
