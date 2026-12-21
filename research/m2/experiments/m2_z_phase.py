"""Offline same-hold Z substitution and paired time windows. No control output."""

import argparse
import json
from pathlib import Path

import numpy as np
from m2_hold_gate import DWELL, LIMIT, gate
from m2_hold_transfer import load
from m2_settling import IDS, read, require
from m2_yaw_turns import PIN


def changes(rows):
    """Index targets by computation tick, not by the next feedback echo."""
    out = []
    for i in range(1, len(rows) - 1):
        for key, a, b in (
            ("feedback", rows[i - 1]["q"], rows[i]["q"]),
            ("target", rows[i]["t"], rows[i + 1]["t"]),
        ):
            for axis, x, y in zip(IDS, a, b, strict=True):
                if x != y:
                    out.append((rows[i]["sample"], key, axis, y - x))
    return out


def window(row, steps, width):
    return [
        [t - row["imu"], key, axis, delta]
        for t, key, axis, delta in steps
        if abs(t - row["imu"]) <= width
    ]


def match(rows, indices, fast, width):
    """Nearest quiet tick in the same hold. No control tick reused."""
    valid = [
        i
        for i, r in enumerate(rows)
        if r["held"] >= LIMIT - DWELL
        and rows[1]["sample"] + width <= r["imu"] <= rows[-2]["sample"] - width
    ]
    options = {
        i
        for i in valid
        if rows[i]["still"] and all(abs(rows[i]["imu"] - t) > width for t in fast)
    }
    for i in indices:
        control = None
        if i in valid and options:
            control = min(
                options, key=lambda j: (abs(rows[i]["held"] - rows[j]["held"]), j)
            )
            options.remove(control)
        yield i, control, i in valid


def analyze(name, inputs, axes):
    rows, model, _ = inputs
    original = gate(rows)
    require(
        len(axes) >= 3 and not original["repeat_frames"] and len(rows) >= len(axes),
        "hold coverage",
    )
    for i, r in enumerate(axes):
        require(
            r["seq"] == rows[i]["seq"]
            and r["held"] == rows[i]["held_us"]
            and r["imu"] == rows[i]["imu_us"]
            # Float filter and six-digit output. Verify every gate separately below.
            and np.allclose(r["w"], rows[i]["gyro"], rtol=0, atol=1e-5)
            and r["still"] == rows[i]["geometry"]
            and r["imu"] <= r["sample"]
            and (not i or axes[i - 1]["sample"] < r["imu"]),
            "time or signal mismatch",
        )
    require(
        axes[-1]["seq"] == original["hit"]
        or (
            not original["hit"]
            and len(rows) > len(axes)
            and axes[-1]["held"] < LIMIT <= rows[len(axes)]["held_us"]
        ),
        "endpoint",
    )
    actual = np.array([r["gyro"] for r in rows])
    actual[: len(axes)] = [r["w"] for r in axes]
    require(gate(rows, actual) == original, "archived speed check")
    z = actual.copy()
    z[:, 2] = model[:, 2]
    swap = gate(rows[: len(axes)], z[: len(axes)])
    over = set(original["fast"])
    remains = set(swap["fast"])
    times = [r["imu"] for r in axes if r["seq"] in over]
    starts = [
        i
        for i, r in enumerate(axes)
        if i
        and r["held"] >= LIMIT - DWELL
        and r["seq"] in over
        and r["seq"] - 1 not in over
    ]
    steps = changes(axes)
    result = {
        "name": name,
        "baseline": original["state"],
        "lost": original["lost"],
        "model_z": swap["state"],
        "model_z_lost": swap["lost"],
        "model_z_hit": swap["hit"],
        "events": [],
        "hardware_clearance": False,
    }
    for width in (50000, 100000, 150000):
        for i, j, complete in match(axes, starts, times, width):
            r = axes[i]
            result["events"].append(
                {
                    "seq": r["seq"],
                    "width": width,
                    "complete": complete,
                    "z": r["w"][2],
                    "predicted_z": float(model[i, 2]),
                    "still_fast": r["seq"] in remains,
                    "changes": window(r, steps, width) if complete else None,
                    "control_seq": axes[j]["seq"] if j is not None else None,
                    "control": window(axes[j], steps, width) if j is not None else None,
                }
            )
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("model", type=Path)
    parser.add_argument("axes", type=Path)
    args = parser.parse_args()
    axes = json.loads(read(args.axes, PIN))
    for key, inputs in load(args.model).items():
        name, n = key.split("-")
        group = [rows for label, rows in axes if label == name]
        print(json.dumps(analyze(key, inputs, group[int(n) - 1]), allow_nan=False))


if __name__ == "__main__":
    main()
