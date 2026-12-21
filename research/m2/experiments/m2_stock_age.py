"""Bound pre-callback backlog in an archived passive window. No USB or actuation."""

import argparse
import json
from bisect import bisect_right
from collections import deque
from itertools import groupby, pairwise
from pathlib import Path

if __package__:
    from .m2_stock_window import LIMIT_US, MOD, check_events, require, review
else:
    from m2_stock_window import LIMIT_US, MOD, check_events, require, review


def _bounds(rows, ppm):
    """Host ns per MCU us <= 1000*(1+ppm/1e6) over each <=500ms sample span.

    Sample i precedes callback i. Thus sample j can be no later than callback
    i plus an upper bound on the MCU interval i..j. Take the tightest such
    bound, never subtract absolute clock epochs. Allow one MCU microsecond
    and 2 us per host stamp for quantization. No absolute age upper bound.
    """
    require(type(ppm) is int and 0 <= ppm <= 100000, "rate allowance")
    check_events(rows)
    candidates = deque()
    elapsed = 0
    rate = 1000000 + ppm
    for i, r in enumerate(rows):
        if i:
            elapsed += (r["sample_us"] - rows[i - 1]["sample_us"]) % MOD
        # Integer picoseconds. Keep the smallest offset among earlier callbacks.
        offset = r["rx_ns"] * 1000 - elapsed * rate
        while candidates and candidates[0][1] < elapsed - 500000:
            candidates.popleft()
        while candidates and candidates[-1][0] >= offset:
            candidates.pop()
        candidates.append((offset, elapsed, r["seq"]))
        best, _, anchor = candidates[0]
        latest_ps = best + (elapsed + 1) * rate + 4000000
        yield (
            {
                "seq": r["seq"],
                "anchor": anchor,
                "callback_floor_us": max(0, (r["rx_ns"] * 1000 - latest_ps) // 1000000),
                "record_floor_us": max(0, (r["ns"] * 1000 - latest_ps) // 1000000),
                "since_callback_ns": r["ns"] - r["rx_ns"],
            },
            latest_ps,
        )


def bounds(rows, ppm):
    for record, _ in _bounds(rows, ppm):
        yield record


def echo_limits(rows, ppm):
    """Long observed echo runs only. Assume one sender, unique command IDs,
    and a source published after its trace entry. Not age at command receipt.
    """
    latest = [t for _, t in _bounds(rows, ppm)]
    stamps = [r["ns"] * 1000 for r in rows]
    elapsed = [0]
    for a, b in pairwise(rows):
        elapsed.append(elapsed[-1] + (b["sample_us"] - a["sample_us"]) % MOD)
    seen = set()
    runs = []
    for cmd, group in groupby(range(len(rows)), key=lambda i: rows[i]["command_seq"]):
        require(cmd not in seen, "reused command")
        seen.add(cmd)
        indices = list(group)
        first, last = indices[0], indices[-1]
        if not first or not cmd or elapsed[last] - elapsed[first] < LIMIT_US:
            continue
        # Source must have been recorded before the first echo was sampled.
        k = bisect_right(stamps, latest[first], hi=first) - 1
        run = {
            "command": cmd,
            "first": rows[first]["seq"],
            "last": rows[last]["seq"],
            "latest_possible_source": None,
        }
        if k >= 0:
            run.update(
                latest_possible_source=rows[k]["seq"],
                first_floor_us=elapsed[first] - elapsed[k],
                last_floor_us=elapsed[last] - elapsed[k],
                first_at_limit=next(
                    rows[i]["seq"]
                    for i in indices
                    if elapsed[i] - elapsed[k] >= LIMIT_US
                ),
            )
        runs.append(run)
    return runs


def summarize(rows, ppm):
    data = list(bounds(rows, ppm))
    late = [r for r in data if r["callback_floor_us"] >= LIMIT_US]
    hidden = [r for r in late if r["since_callback_ns"] < LIMIT_US * 1000]
    return {
        "ppm": ppm,
        "frames": len(data),
        "long_echo_runs": echo_limits(rows, ppm),
        "peak": max(data, key=lambda r: r["callback_floor_us"]),
        "late_at_callback": len(late),
        "late_at_record": sum(r["record_floor_us"] >= LIMIT_US for r in data),
        "short_local_interval_despite_backlog": len(hidden),
        "largest_local_ns_in_hidden_set": max(
            (r["since_callback_ns"] for r in hidden), default=None
        ),
        "sequences": [r["seq"] for r in late],
    }


def analyze(root):
    before = json.loads((root / "before.json").read_bytes())
    after = json.loads((root / "after.json").read_bytes())
    windows = [
        json.loads(line) for line in (root / "windows.jsonl").read_text().splitlines()
    ]
    require(before["result"]["blockers"] == after["result"]["blockers"] == [], "health")
    totals = review(before["end"], windows, after["end"])["combined"]
    by_seq = {}
    for snap in windows:
        for r in snap["setup"]["events"]:
            require(by_seq.setdefault(r["seq"], r) == r, "conflicting sequence")
    rows = [by_seq[(totals["first"] + i) % MOD] for i in range(totals["intervals"] + 1)]
    return {
        "hardware_clearance": False,
        "clock_assumption_verified": False,
        "results": [summarize(rows, ppm) for ppm in (0, 1000, 10000, 100000)],
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    print(json.dumps(analyze(parser.parse_args().directory), indent=2))
