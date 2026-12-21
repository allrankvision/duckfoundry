"""Causal offline DISARM scheduler and separate retrospective deadline screen."""

import json
from bisect import bisect_right
from collections import deque
from itertools import pairwise

from m2_dispatch_window import GAP, Timeline
from m2_historical_lineage import PINS, analyze, require

MS = 1_000_000
WATCH = {3590, 105572, 3539, 24321, 24323}


def schedule(rows, pauses, guard, cost, *, even_wait=0):
    """Latest-only, no catch-up. Process RX before an equal-time timer.

    The harness defers wake or return falling inside a recorded GC pause.
    No future stamp, next pause, or MCU deadline is passed to the decision.
    """
    require(min(guard, cost, even_wait) >= 0, "negative budget")
    # A second frame can move a pending timer earlier. Looking up the
    # original timer must not consume pauses needed by the replacement.
    merged = []
    for a, b in sorted(pauses):
        require(a <= b, "reversed pause")
        if merged and a <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(b, merged[-1][1]))
        else:
            merged.append((a, b))
    starts = [p[0] for p in merged]

    def resume(now):
        i = bisect_right(starts, now) - 1
        return max(now, merged[i][1]) if i >= 0 else now

    previous = -GAP
    slot = -1
    latest = None
    wake = None
    for row in rows:
        # A return is not a peer receipt. Freeze source at entry.
        if wake is not None and wake < row[17] and 0 <= wake - latest[16] < 75 * MS:
            previous = resume(wake + cost)
            slot = latest[0] // 2
            yield latest[0], wake, previous
        latest = row
        require(row[7:9] == (225, 32767) and not row[15], "not unloaded")
        # Offer the second source in this slot a bounded chance to replace the first.
        delay = guard + (even_wait if row[0] % 2 == 0 else 0)
        wake = (
            None
            if row[0] // 2 <= slot
            else resume(max(previous + GAP, row[17] + delay))
        )
    # Never flush past the end of observation.


def upper_times(rows):
    """Offline scorer only. A control take precedes sampling, then host decode.

    Assume >=990 Linux ns per MCU us over at most 0.5 s. A future decode
    provides another upper bound, never a timestamp for a scheduling action.
    Allow 4 us of host stamp uncertainty plus 1 us of MCU quantization.
    """
    q = deque()
    out = {}
    for r in reversed(rows):
        sample = r[1]
        while q and q[0][0] > sample + 500000:
            q.popleft()
        intercept = r[16] - 990 * sample
        while q and q[-1][1] >= intercept:
            q.pop()
        q.append((sample, intercept))
        out[r[0]] = q[0][1] + 990 * sample + 5000
    return out


def score(timeline, upper, window, sends, focus, expired):
    first, last = window
    marked = [s for s in sends if first <= s[0] < 183000]
    require(
        all(a[0] // 2 < b[0] // 2 and a[2] + GAP <= b[1] for a, b in pairwise(sends)),
        "ordering",
    )
    slots = {s[0] // 2 for s in marked}
    missed = sorted(set(range(1500, 91500)) - slots)
    active = [r for r in timeline.rows if first - 1 <= r[0] <= last]
    samples = [timeline.rx[s[0]][1] for s in sends]
    margins = []
    targets = []
    for prev, r in pairwise(active):
        if r[0] != prev[0] + 1:
            continue
        # To prevent old-source expiry, a replacement must be taken by
        # the PREVIOUS tick, and its source must be fresh at this sample.
        k = bisect_right(samples, r[1] - 75000)
        require(k < len(sends), "missing trailing context")
        seq, begin, end = sends[k]
        slack = upper[prev[0]] - begin
        margins.append((slack, r[0]))
        if r[0] in focus:
            targets.append(
                {
                    "tick": r[0],
                    "frame": seq,
                    "start_slack_ns": slack,
                    "return_slack_ns": upper[prev[0]] - end,
                    "prior_rx_slack_ns": prev[16] - begin,
                }
            )
    failures = [tick for slack, tick in margins if slack < 0]
    return {
        "sends": len(marked),
        "tightest_tick": min(margins)[1],
        "max_decode_to_return_ns": max(
            end - timeline.rx[seq][16] for seq, _, end in marked
        ),
        "return_overdue": sum(
            end - timeline.rx[seq][16] >= 75 * MS for seq, _, end in marked
        ),
        "missed": missed,
        "max_start_gap_ns": max(b[1] - a[1] for a, b in pairwise(marked)),
        "min_start_slack_ns": min(margins)[0],
        "negative": failures,
        "new_negative": sorted(set(failures) - expired),
        "under_ms": {
            str(i): sum(s < i * MS for s, _ in margins) for i in (0, 5, 10, 15, 20)
        },
        "targets": targets,
        "checked_pairs": len(margins),
    }


def run(name, waits=(0,)):
    tl = Timeline(name)
    w = tl.words
    hist = analyze(tl.rows, list(tl.tx.values()), w)
    rows = [r for r in tl.rows if 2900 <= r[0] <= 183040]
    require(all(a[1] < b[1] and a[17] < b[17] for a, b in pairwise(rows)), "clock wrap")
    upper = upper_times(rows)
    visible = [r for r in rows if w[5] <= r[0] <= w[6] and r[4] == 0]
    require(
        all(tl.tx[r[3]][5] <= upper[r[0]] for r in visible),
        "actual take contradicts bound",
    )
    expired = {e["tick"] for e in hist["expired"]}
    data = {}
    for guard, cost in (
        (500000, MS),
        (0, 0),
        (500000, 2 * MS),
        (2 * MS, MS),
        (2 * MS, 4 * MS),
    ):
        for wait in waits:
            sent = list(schedule(rows, tl.pauses, guard, cost, even_wait=wait))
            key = f"{guard}/{cost}" + (f"/{wait}" if wait else "")
            data[key] = score(
                tl,
                upper,
                w[5:7],
                sent,
                (WATCH & expired) | ({24322} if 24321 in expired else set()),
                expired,
            )
    return data


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--compare-phase",
        action="store_true",
        help="also wait up to 10 or 12 ms on even frames",
    )
    waits = (0, 10 * MS, 12 * MS) if parser.parse_args().compare_phase else (0,)
    for name in PINS:
        print(json.dumps({name: run(name, waits)}), flush=True)
