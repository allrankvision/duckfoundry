"""Offline cross-record residual stress. Never modify a device or a safety threshold."""

import argparse
import io
import json
from collections import Counter
from pathlib import Path

import numpy as np
from m2_hold_gate import gate
from m2_stand_deadline import read, require, run

MANIFEST = "3563b8c12c11969c52a6b0b2841943b9a58077eed4b9bb5efe6e07bffc7b1ef4"
SCALES = {
    "baseline": (0, 0, 0),
    "full": (1, 1, 1),
    "no_x": (0, 1, 1),
    "no_y": (1, 0, 1),
    "no_z": (1, 1, 0),
    "75%": (0.75,) * 3,
    "50%": (0.5,) * 3,
}


def load(folder):
    pins = {
        n: h
        for h, n in (
            line.split()
            for line in read(folder / "SHA256SUMS", MANIFEST).decode().splitlines()
        )
    }
    counts = Counter()
    holds = {}
    for item in run(hold_inputs=True):
        name = item["name"]
        counts[name] += 1
        key = f"{name}-{counts[name]}"
        file = key + "-0.npz"
        rows = item["hold"]
        require(not item.get("diff_phase", {}).get(6), "target mismatch")
        with np.load(
            io.BytesIO(read(folder / file, pins[file])), allow_pickle=False
        ) as z:
            require(np.array_equal(z["seq"], [r["seq"] for r in rows]), "sequence")
            model = z["nearest"].astype(float)
        observed = np.array([r["gyro"] for r in rows])
        require(model.shape == observed.shape == (len(rows), 3), "shape")
        residual = observed - model
        require(gate(rows, model + residual) == gate(rows), "self reconstruction")
        holds[key] = rows, model, residual
    require(counts == Counter(diag01=1, diag02=1, yaw01=1, yaw02=3), "coverage")
    return holds


def stress(target, donor, shift):
    rows, model, _ = target
    source, _, residual = donor
    require(shift in (-1, 0, 1), "shift")
    a, b = max(-shift, 0), max(shift, 0)
    n = min(len(rows) - a, len(source) - b)
    require(n > 0, "no overlap")

    def elapsed(series):
        return np.array([(r["imu_us"] - series[0]["imu_us"]) % 2**32 for r in series])

    drift = elapsed(rows)[a : a + n] - elapsed(source)[b : b + n]
    for mode, scale in SCALES.items():
        speed = model[a : a + n] + residual[b : b + n] * scale
        result = gate(rows[a : a + n], speed)
        yield {
            "shift": shift,
            "count": n,
            "max_delta_us": int(abs(drift).max()),
            "mode": mode,
            "state": result["state"],
            "lost": result["lost"],
            "hit": result["hit"],
            "hardware_clearance": False,
        }


def pairs(holds):
    for target in holds:
        for donor in holds:
            if target.startswith("yaw02-") != donor.startswith("yaw02-"):
                yield target, donor


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    holds = load(parser.parse_args().folder)
    for target, donor in pairs(holds):
        for shift in (0, -1, 1):
            for row in stress(holds[target], holds[donor], shift):
                print(
                    json.dumps(dict(target=target, donor=donor, **row), allow_nan=False)
                )
