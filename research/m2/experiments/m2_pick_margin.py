"""Offline M2T1 replacement and last useful pick bounds, using archived clocks only.

The model permits variable oscillator rates within the stated envelope.
No estimated clock offset, packet transit time or device permission is exported.
"""

import json
from collections import Counter
from itertools import pairwise

import m2_dispatch_window as dispatch
import m2_echo_join as echo
import numpy as np
from m2_archive_clock import PAD_NS
from m2_historical_lineage import PINS, analyze, require

LIMIT = 75000


def clocks(samples, sends, decodes, drift):
    """Envelope of H(m), Linux ns at the beginning of MCU microsecond m.

    Echo is sampled after the corresponding host submission begins, before
    Linux decodes the feedback. Allow a full MCU microsecond for quantization.
    Each bound propagates in both directions. Future events are offline only.
    """
    require(type(drift) is int and 0 <= drift <= 100, "invalid rate")
    low, high = 1000 - drift, 1000 + drift
    m, s, d = (np.asarray(v) for v in (samples, sends, decodes))
    require(
        all(
            v.ndim == 1 and v.dtype == np.int64 and v.shape == m.shape
            for v in (m, s, d)
        )
        and len(m) >= 2,
        "invalid anchors",
    )
    require(
        0 < m[0]
        and m[-1] < 2**32
        and 0 < s[0]
        and d[-1] < 2**52
        and np.all(np.diff(m) > 0)
        and np.all(np.diff(d) > 0)
        and np.all(np.diff(s) >= 0)
        and np.all(s <= d),
        "anchor order",
    )
    left = s - PAD_NS - high
    right = d + PAD_NS
    earliest = np.maximum(
        np.maximum.accumulate(left - low * m) + low * m,
        np.maximum.accumulate((left - high * m)[::-1])[::-1] + high * m,
    )
    latest = np.minimum(
        np.minimum.accumulate(right - high * m) + high * m,
        np.minimum.accumulate((right - low * m)[::-1])[::-1] + low * m,
    )
    require(np.all(earliest <= latest), "inconsistent clocks")
    return earliest, latest + high


def start_floor(frames, max_work):
    """Within each unbroken segment, period is the difference of tick starts.

    start <= sample <= check <= start + min(work, peak check elapsed).
    The first recorded period of each segment is deliberately not used.
    """
    seq, stamp, period, work = (frames[:, i] for i in (0, 1, 5, 6))
    require(
        np.all(np.diff(seq) > 0)
        and np.all(period > 0)
        and np.all(work > 0)
        and 0 < max_work < 20000,
        "bad periods",
    )
    starts = np.empty_like(stamp)
    for group in np.split(np.arange(len(seq)), np.where(np.diff(seq) != 1)[0] + 1):
        offsets = np.cumsum(period[group])
        offsets -= offsets[0]
        floor = np.max(stamp[group] - offsets - np.minimum(work[group], max_work))
        starts[group] = floor + offsets
    require(np.all(starts <= stamp), "inconsistent starts")
    return starts


def compare(low, high):
    """Signed time still available at a host stamp, positive when early."""
    require(low <= high, "inverted budget")
    return "late" if high < 0 else "early" if low > 0 else "unknown"


def replacement_pairs(ledger):
    accepted = [r for r in ledger if r[5] != "skipped"]
    return list(pairwise(accepted))


def periods(tl, ledger, split_us=10_000_000):
    """Peak ranges on the MCU clock. Include holds, consume after checking.
    A hidden sample has a later visible upper endpoint, never an exact time.
    """
    w = tl.words
    first, end = w[5:7]
    changes = {r[6]: r for r in ledger if r[5] != "skipped"}
    require(len(changes) == w[4], "incomplete handoff list")
    split = tl.rx[first][1] + split_us
    phases = {}
    for name in ("initial", "sustained"):
        phases[name] = {
            "checked": 0,
            "expired": 0,
            "max_low_us": 0,
            "max_high_us": 0,
            "max_sample_frame": None,
            "hidden": [],
        }
    previous = None
    winners = []
    for seq in range(first, end + 1):
        if previous:
            known = seq in tl.rx
            sample = tl.rx[seq if known else seq + 1][1]
            require(
                known or (tl.rx[seq - 1][1] < split) == (sample < split),
                "hidden boundary",
            )
            phase = phases["initial" if sample < split else "sustained"]
            if known:
                low = sample - previous[2]
                high = low + min(tl.rx[seq][6], w[25])
                require(0 < low <= w[22], "invalid age")
                phase["expired"] += int(low >= LIMIT)
                if low > phase["max_low_us"]:
                    phase["max_low_us"], phase["max_sample_frame"] = low, seq
            else:
                phase["hidden"].append(seq)
                high = sample - previous[2] + w[25]
            if high >= w[22]:
                winners.append(seq)
            phase["max_high_us"] = max(phase["max_high_us"], min(w[22], high))
            phase["checked"] += 1
        if seq in changes:
            previous = changes[seq]
    require(
        winners and sum(x["expired"] for x in phases.values()) == w[10],
        "unresolved expiry",
    )
    for phase in phases.values():
        if (
            phase["max_high_us"] == w[22]
            and sum(x["max_high_us"] == w[22] for x in phases.values()) == 1
        ):
            phase["max_low_us"] = w[22]
    phases["possible_peak_ticks"] = winners
    base, stop = tl.rx[first][16], tl.rx[end][16]
    phases["gc_offsets_ns"] = [
        [start - base, finish - base]
        for start, finish in tl.pauses
        if start <= stop and finish >= base
    ]
    return phases


def run(name):
    echo.pinned(name)
    tl = dispatch.Timeline(name)
    w = tl.words
    ledger = []
    report = analyze(tl.rows, list(tl.tx.values()), w, ledger.append)
    require(not any(w[11:16]) and w[34] < LIMIT, "unsafe archive")
    expired = {}
    for e in report["expired"]:
        expired.setdefault(e["old"], []).append(e["tick"])
    frames = np.array([r for r in tl.rows if w[5] <= r[0] <= w[6]], dtype=np.int64)
    index = {int(r[0]): i for i, r in enumerate(frames)}
    tx = np.array([tl.tx[r[3]][5] for r in frames], dtype=np.int64)
    floor = start_floor(frames, w[25])
    evidence = {}
    absent = Counter()
    candidates = []
    phase = periods(tl, ledger)
    for a, b in replacement_pairs(ledger):
        old = a[0]
        tick = b[6]
        if b[5] != "observed":
            absent["hidden_take"] += 1
            continue
        age = tl.rx[tick][1] - a[2]
        require(0 < age <= w[22] and (age >= LIMIT) == (old in expired), "prior age")
        # For each expired old source, use its first failure only. The last
        # possible rescue is one tick BEFORE that, not the late adoption tick.
        goal = expired.get(old, [tick])[0] - 1
        if goal not in index or b[1] not in index:
            absent["outside_or_missing"] += 1
            continue
        candidates.append((a, b, goal, age))
    require(len(candidates) + sum(absent.values()) == w[4] - 1, "pair count")
    # Missed status frames do not get a fictitious timestamp.
    for drift in (50, 10):
        lo, hi = clocks(frames[:, 1], tx, frames[:, 16], drift)
        # Take happens after control start, before sampling.
        lower = lo - (frames[:, 1] - floor) * (1000 + drift)
        stats = Counter()
        detail = []
        for a, b, goal, age in candidates:
            src = index[b[1]]
            g = index[goal]
            y = index[b[6]]
            decoded, locked = tl.rx[b[1]][16:18]
            submit = b[3]
            require(decoded <= locked <= submit <= tl.rx[b[6]][16], "time order")
            window = (int(lower[g]) - submit - PAD_NS, int(hi[g]) - submit + PAD_NS)
            status = compare(*window)
            stats[status] += 1
            if age < 67500:
                continue
            times = {}
            for label, stamp in (
                ("decode", decoded),
                ("record", locked),
                ("submit", submit),
            ):
                budget = [int(lower[g]) - stamp - PAD_NS, int(hi[g]) - stamp + PAD_NS]
                times[label] = [compare(*budget), *budget]
            # Arrival at the peer and selection are not individually recorded.
            # The following upper endpoint is at the visible adoption sample.
            incoming = [
                max(0, decoded - PAD_NS - int(hi[src])),
                decoded + PAD_NS - int(lo[src]),
            ]
            downstream = [
                max(0, int(lower[y]) - submit - PAD_NS),
                int(hi[y]) - submit + PAD_NS,
            ]
            require(
                incoming[0] <= incoming[1] and downstream[0] <= downstream[1],
                "negative interval",
            )
            overlaps = [
                [l - decoded, r - decoded]
                for l, r in tl.pauses
                if l < submit and r > a[3]
            ]
            detail.append(
                {
                    "old": a[0],
                    "command": b[0],
                    "source": b[1],
                    "goal": goal,
                    "expired": expired.get(a[0], []),
                    "taken": b[6],
                    "old_age_at_sample_us": age,
                    "remaining_at_check_us": [
                        LIMIT - min(w[22], age + tl.rx[b[6]][6]),
                        LIMIT
                        - (w[22] if phase["possible_peak_ticks"] == [b[6]] else age),
                    ],
                    "source_to_decode_ns": incoming,
                    "decode_to_record_ns": locked - decoded,
                    "record_to_submit_ns": submit - locked,
                    "submit_to_take_ns": downstream,
                    "gc_relative_decode_ns": overlaps,
                    "budget_ns": times,
                }
            )
        require(
            {r["old"] for r in detail if r["expired"]} == expired.keys(), "lost failure"
        )
        evidence[drift] = {"counts": dict(stats), "pressure": detail}
    return {
        "rates": evidence,
        "skipped": report["skip_ids"],
        "excluded": dict(absent),
        "max_prior_us": w[22],
        "phases": phase,
        "hardware_clearance": False,
    }


if __name__ == "__main__":
    print(json.dumps({name: run(name) for name in PINS}, sort_keys=True))
