"""Offline timing sensitivity, no IMU values, LPF or control logic changed."""

import hashlib
import itertools
import json
from bisect import bisect_right
from pathlib import Path
from statistics import median

RUNS = Path(__file__).resolve().parents[1] / "runs"
TRACE = RUNS / "m2-goal-p0return-20261220/stock/baseline/trace.json"
OUT = RUNS / "m2-imu-sync-20261221"
TICK = 10_000


def status_cost(probe_us, attempt, locked=False):
    """Successful 1-based STATUSINT attempt, or None for all 25 not ready.

    Return added work BEFORE the 12-byte read. No read follows a timeout.
    """
    if type(probe_us) is not int or probe_us < 0:
        raise ValueError("probe duration")
    if attempt is None:
        return 25 * (probe_us + 200)
    if type(attempt) is not int or not 1 <= attempt <= 25:
        raise ValueError("attempt")
    return attempt * probe_us + (attempt - 1) * 200 + (0 if locked else 20)


def skipped(elapsed_us):
    """Measured from scheduled tick through publication and deadline check."""
    if elapsed_us < 0:
        raise ValueError("elapsed")
    return elapsed_us // TICK


def held(age_us, *, failed=False, zeros=0):
    """Isolated failure/zero streak after a good frame, not reset recovery."""
    if age_us < 0 or zeros < 0:
        raise ValueError("invalid age or streak")
    ok = not failed and zeros < 10 and age_us <= 500000
    return {"publish_imu_ok": ok, "exceeds_entry_age": age_us > 20000}


def history():
    data = TRACE.read_bytes()
    if (
        hashlib.sha256(data).hexdigest()
        != "f8f68e5966814cbd7dd31e99821dbd01be53db35daf8b37d9e8b3e9b6c62b836"
    ):
        raise ValueError("archive mismatch")
    rows = [
        x
        for x in json.loads(data)["events"]
        if x["kind"] == "feedback" and 9774 <= x["seq"] <= 11777
    ]
    if [x["seq"] for x in rows] != list(range(9774, 11778)) or any(
        x["enabled"] or not x["imu_ok"] or x["angles"] != rows[0]["angles"]
        for x in rows
    ):
        raise ValueError("expected continuous, unloaded static history")
    return [x["sample_us"] for x in rows], [x["imu_us"] for x in rows]


def completions(samples, visible, hidden_after=None):
    """Optional synthetic completion after the final prior control stamp in each long gap."""
    events = [visible[0]]
    for i, (a, b) in enumerate(itertools.pairwise(visible)):
        if a == b:
            continue
        if b - a > 15000 and hidden_after is not None:
            events.append(samples[i] + hidden_after)
        events.append(b)
    if any(a >= b for a, b in itertools.pairwise(events)):
        raise ValueError("nonmonotonic synthetic times")
    return events


def replay(
    samples, events, *, advance=0, cost=0, publish=0, early=0, publish_first=True
):
    """Assume no skipped task slots. Equal timestamps need an explicit ordering."""
    if min(advance, cost, publish, early) < 0:
        raise ValueError("negative delay")
    finished = [v - advance + cost for v in events]
    ready = [v + publish for v in finished]
    observed = []
    for sample in samples:
        take = sample - early
        k = bisect_right(ready, take - int(not publish_first)) - 1
        observed.append(finished[k] if k >= 0 else None)
    return observed


def metrics(samples, observed):
    # Drop first control tick in all scenarios, since no prehistory is available.
    stamps = observed[1:]
    if None in stamps:
        raise ValueError("insufficient history")
    ages = [s - t for s, t in zip(samples[1:], stamps)]
    dup = [a == b for a, b in itertools.pairwise(stamps)]
    return {
        "pairs": len(dup),
        "repeats": sum(dup),
        "consecutive": sum(a and b for a, b in itertools.pairwise(dup)),
        "max_age": max(ages),
        "median_age": median(ages),
        "age_over_20ms": sum(a > 20000 for a in ages),
        "finish_plus_5000_over_20ms": sum(a + 5000 > 20000 for a in ages),
    }


def run():
    s, v = history()
    ages = [a - b for a, b in zip(s, v)]
    baseline = {
        "frames": len(s),
        "repeats": sum(a == b for a, b in itertools.pairwise(v)),
        "min_age": min(ages),
        "median_age": median(ages),
        "max_age": max(ages),
    }
    costs = {
        "locked": status_cost(50, 1, True),
        "ready": status_cost(50, 1),
        "second": status_cost(50, 2),
        "last": status_cost(50, 25),
    }
    scenarios = dict(
        original={},
        **{name: {"cost": c} for name, c in costs.items()},
        late_publish={"publish": 250},
        earlier_take={"early": 250},
        ready_with_publish_and_take={
            "cost": costs["ready"],
            "publish": 100,
            "early": 150,
        },
        earlier_500={
            "advance": 500,
            "cost": costs["ready"],
            "publish": 100,
            "early": 150,
        },
        earlier_start={
            "advance": 1000,
            "cost": costs["ready"],
            "publish": 100,
            "early": 150,
        },
        last_late={"cost": costs["last"], "publish": 1000},
        tie_publish_first={"publish": 75},
        tie_take_first={"publish": 75, "publish_first": False},
    )
    results = {}
    for gap in (None, 1, 300):
        events = completions(s, v, gap)
        if replay(s, events) != v:
            raise ValueError("reconstruction changed observed history")
        results[str(gap)] = {
            "events": len(events),
            "cases": {
                key: metrics(s, replay(s, events, **kw))
                for key, kw in scenarios.items()
            },
        }
    delayed = replay(s, completions(s, v), cost=costs["second"])
    index = next(i for i, t in enumerate(delayed) if t is not None and s[i] - t > 20000)
    example = [
        {
            "seq": 9774 + i,
            "sample": s[i],
            "original": v[i],
            "delayed": delayed[i],
            "delayed_age": s[i] - delayed[i],
        }
        for i in range(index - 2, index + 2)
    ]
    boundaries = {
        name: {"added": c, "max_other_work_no_skip": TICK - 1 - c}
        for name, c in {**costs, "timeout_no_burst": status_cost(50, None)}.items()
    }
    return {
        "baseline": baseline,
        "second_example": example,
        "timing_us": scenarios,
        "scenarios": results,
        "budget_us": boundaries,
        "held": [dict(age=a, **held(a)) for a in (20000, 20001, 500000, 500001)],
    }


if __name__ == "__main__":
    report = run()
    OUT.mkdir(exist_ok=True)
    (OUT / "report.json").write_text(json.dumps(report, indent=2) + "\n")
    print(report["baseline"])
    for key in report["timing_us"]:
        print(
            key,
            [
                (
                    r["cases"][key]["repeats"],
                    r["cases"][key]["max_age"],
                    r["cases"][key]["age_over_20ms"],
                )
                for r in report["scenarios"].values()
            ],
        )
