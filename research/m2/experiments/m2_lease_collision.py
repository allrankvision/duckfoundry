"""Cross-check serial poll cost against measured lock overlap in concurrent replay."""

import argparse
import json
from bisect import bisect_left
from collections import Counter
from pathlib import Path

import m2_lease_timing as builds
import m2_luwu_concurrent_review as audit
from m2_luwu_concurrent import check, summary
from m2_policy_window import source_phase


def intersect(locks):
    """For each recorded acquisition, find any lease hold observed during entry.

    Not a causal wait measurement. The acquisition timer includes bookkeeping
    and Python scheduling. Check all previous holds, not just the last owner.
    """
    result = []
    last = 0
    for i, (_, start, lo, hi) in enumerate(locks):
        check(start <= lo <= hi and lo >= last, "inconsistent lock trace")
        last = hi
        j = i - 1
        total = 0
        while j >= 0 and locks[j][3] > start:
            name, _, a, b = locks[j]
            if name == "voice-motion-lease":
                total += b - max(a, start)
            j -= 1
        check(0 <= total <= lo - start, "invalid overlap")
        result.append(total)
    return result


def match(locks, rx, submits, result):
    phases = source_phase(rx, submits, locks, result)
    overlap = intersect(locks)
    policy = [i for i, r in enumerate(locks) if r[0] == "policy50"]
    ends = [locks[i][3] for i in policy]
    received = [i for i, r in enumerate(locks) if r[0] == "MainThread"]
    spans = {due: i for (_, due, _, _), i in zip(rx, received, strict=True)}
    rows = []
    for number, due, sent in submits:
        if not result["cut"] <= sent < result["end"]:
            continue
        idx = bisect_left(ends, sent)
        take = policy[idx - 2]
        origin = spans[due]
        check(
            locks[origin][3] <= locks[take][2]
            and locks[policy[idx]][2] <= sent <= ends[idx],
            "wrong lock map",
        )
        during = policy[idx - 4 : idx + 1]
        wait = sum(overlap[i] for i in during)
        rx_wait = overlap[origin]
        future = spans.get(due + 10_000_000)
        elapsed = sent - due
        rows.append(
            {
                "number": number,
                "age": elapsed,
                "poll_step": wait,
                "poll_input": rx_wait,
                "poll_next": overlap[future] if future is not None else 0,
            }
        )
    check(len(rows) == sum(phases.values()), "missing submissions")
    return phases, rows


def report(root, ticks):
    arms = {}
    for arm in ("full", "lite"):
        pins = builds.build.inventory(builds.sources(arm))
        merged = []
        counts = Counter()
        for block in range(len(builds.ORDER)):
            folder = root / f"{block}-{arm}"
            _, r = audit.verify(folder, arm, ticks, pins)
            phases, values = match(
                audit.parse(folder, "locks"),
                audit.parse(folder, "receive"),
                audit.parse(folder, "submit"),
                r,
            )
            counts.update(phases)
            merged.extend(values)
        late = [r for r in merged if r["age"] >= 10_000_000]
        arms[arm] = {
            "n": len(merged),
            "phases": dict(counts),
            "age_us": summary([r["age"] for r in merged]),
            "late": len(late),
            "late_with_overlap": sum(
                bool(r["poll_step"] or r["poll_input"] or r["poll_next"]) for r in late
            ),
            **{
                key: {
                    "hits": sum(r[key] > 0 for r in merged),
                    "max_us": max(r[key] for r in merged) / 1000,
                }
                for key in ("poll_step", "poll_input", "poll_next")
            },
        }
    return {"arms": arms, "hardware_clearance": False}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("--ticks", type=int, default=2004)
    options = parser.parse_args()
    print(json.dumps(report(options.root, options.ticks), indent=2))
