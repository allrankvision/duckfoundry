"""Isolate the angular-speed test on an archived hold, no motion or fitting.

Only test reaching ten seconds. A counterfactual reaching the threshold
does not demonstrate safe fade, support, or completion of a cycle.
"""

import argparse
import json
from pathlib import Path

import numpy as np
from m2_stand_deadline import require, run

LIMIT = 12_500_000
DWELL = 10_000_000


def gate(rows, speeds=None):
    require(bool(rows), "empty hold")
    if speeds is not None:
        require(
            speeds.shape == (len(rows), 3) and np.isfinite(speeds).all(),
            "model coverage",
        )
        # Match float32 arithmetic in the archived control loop.
        v = speeds.astype(np.float32)
        norm = np.sqrt(v[:, 0] * v[:, 0] + v[:, 1] * v[:, 1] + v[:, 2] * v[:, 2])
    start = hit = lost = None
    # Independent evidence requirement only. Never extend the motion deadline
    # or change firmware behavior to obtain a better observed streak.
    observed_start = observed_hit = None
    repeats = []
    maximum = 0
    fast = []
    for i, r in enumerate(rows):
        t = r["held_us"]
        if i:
            prev = rows[i - 1]
            delta = (r["imu_us"] - prev["imu_us"]) % 2**32
            require(
                r["seq"] == prev["seq"] + 1
                and 0 < t - prev["held_us"] <= 20000
                and delta <= 20000
                and bool(delta) == r["fresh"],
                "clock or sequence",
            )
        slow = r["slow"] if speeds is None else norm[i] <= 2
        if not slow:
            fast.append(r["seq"])
        if not r["fresh"]:
            repeats.append(r["seq"])
        if not (r["fresh"] and slow and r["geometry"]):
            observed_start = None
        elif observed_start is None:
            observed_start = r
        if observed_start is not None and observed_hit is None and t < LIMIT:
            elapsed = t - observed_start["held_us"]
            imu_elapsed = (r["imu_us"] - observed_start["imu_us"]) % 2**32
            if min(elapsed, imu_elapsed) >= DWELL:
                observed_hit = r["seq"]
        if not (slow and r["geometry"]):
            start = None
        elif r["fresh"] and start is None:
            start = r
        age = 0 if start is None else t - start["held_us"]
        dwell = (
            min(age, (r["imu_us"] - start["imu_us"]) % 2**32)
            if start and r["fresh"]
            else 0
        )
        if speeds is None:
            require(
                (start is not None) == r["quiet"] and dwell == r["dwell_us"],
                "firmware disagreement",
            )
        if t < LIMIT:
            maximum = max(maximum, dwell)
            if dwell >= DWELL and hit is None:
                hit = r["seq"]
        if hit is None and lost is None and (t - age >= LIMIT - DWELL or t >= LIMIT):
            lost = r["seq"]
    require(not (lost and hit), "late success")
    return {
        "hit": hit,
        "repeat_frames": repeats,
        "first_uninterrupted_hit": observed_hit,
        "uninterrupted_at_hit": hit is not None and hit == observed_hit,
        "lost": lost,
        "best_before_cutoff_us": maximum,
        "state": "reached" if hit else "missed" if lost else "truncated",
        "fast": fast,
    }


def review(folder):
    counts = {}
    for trial in run(hold_inputs=True):
        name = trial["name"]
        counts[name] = cycle = counts.get(name, 0) + 1
        rows = trial["hold"]
        obs = gate(rows)
        require(
            obs["lost"] == trial.get("lost", {}).get("seq")
            and obs["hit"] == (None if trial["fade"][2] else trial["fade"][0]),
            "original result",
        )
        require(not trial.get("diff_phase", {}).get(6), "target mismatch")
        for offset in ("0", "-0.5", "0.5"):
            with np.load(
                folder / f"{name}-{cycle}-{offset}.npz", allow_pickle=False
            ) as data:
                require(
                    np.array_equal(data["seq"], [r["seq"] for r in rows]),
                    "model sequence",
                )
                for rounding in ("nearest", "floor", "ceil"):
                    sim = gate(rows, data[rounding])
                    lost = obs["lost"]
                    index = None if lost is None else lost - rows[0]["seq"]
                    yield {
                        "trial": name,
                        "cycle": cycle,
                        "offset": offset,
                        "rounding": rounding,
                        "observed": obs,
                        "modeled": sim,
                        "count": len(rows),
                        "at_loss": None
                        if lost is None
                        else {
                            "held_us": rows[index]["held_us"],
                            "measured": rows[index]["speed"],
                            "modeled": float(np.linalg.norm(data[rounding][index])),
                            "near": any(abs(f - lost) <= 1 for f in sim["fast"]),
                        },
                        "hardware_clearance": False,
                    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    for item in review(parser.parse_args().folder):
        print(json.dumps(item, allow_nan=False))
