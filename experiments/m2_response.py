"""Matched feedback windows around three historical gyro events. No device I/O."""

import argparse
import csv
import json
import math
import sys
from pathlib import Path
from statistics import median

TICK = 360 / 4095
MOTORS = [*range(10, 15), *range(20, 25), *range(30, 35)]
# Pitch gain and first crossing in the independently identified late burst.
EVENTS = {"charge10": (24, 13307), "charge12": (24, 12808), "charge15": (21, 8444)}


def metrics(z):
    """z is indexed relative to one event or its time-matched successful control."""
    for i in range(-63, 13):
        r = z[i]
        if (
            r["posture_status"] != 258
            or not r["enabled"]
            or r["mask"] != 32767
            or not r["imu_ok"]
            or any(r["servo_errors"])
            or r["watchdog"]
            or not 0 <= r["sample_us"] - r["imu_us"] <= 20000
        ):
            raise ValueError("unhealthy hold")
        for key, size in (
            ("angles", 15),
            ("targets", 15),
            ("imu_acc_ms2", 3),
            ("gyro_corrected", 3),
            ("knee_load_raw", 2),
        ):
            if len(r[key]) != size or not all(math.isfinite(x) for x in r[key]):
                raise ValueError(key)
        if i > -63 and (
            r["seq"] != z[i - 1]["seq"] + 1
            or any(not 0 < r[k] - z[i - 1][k] <= 20000 for k in ("imu_us", "sample_us"))
        ):
            raise ValueError("missing, repeated or out-of-order feedback")
    baseline = [
        median(z[i]["imu_acc_ms2"][axis] for i in range(-62, -12)) for axis in range(3)
    ]
    window = range(-12, 13)

    def changes(k):
        return [i for i in window if z[i][k] != z[i - 1][k]]

    def first(k):
        return next(iter(changes(k)), None)

    def axes(k):
        moved = {
            MOTORS[a]
            for i in changes(k)
            for a in range(15)
            if z[i][k][a] != z[i - 1][k][a]
        }
        return " ".join(map(str, sorted(moved)))

    def peak_ticks(k, start, end):
        return round(
            max(
                abs(a - b)
                for i in range(start + 1, end + 1)
                for a, b in zip(z[i][k], z[start][k], strict=True)
            )
            / TICK,
            3,
        )

    return {
        "peak_accel_delta_m_s2": round(
            max(math.dist(z[i]["imu_acc_ms2"], baseline) for i in window), 4
        ),
        "peak_rate_dps": round(
            max(math.hypot(*z[i]["gyro_corrected"]) for i in window), 4
        ),
        "first_target_frame": first("targets"),
        "first_encoder_frame": first("angles"),
        "first_knee_raw_frame": first("knee_load_raw"),
        "target_axes": axes("targets"),
        "encoder_axes": axes("angles"),
        "target_pre_ticks": peak_ticks("targets", -13, 0),
        "target_post_ticks": peak_ticks("targets", 0, 12),
        "encoder_pre_ticks": peak_ticks("angles", -13, 0),
        "encoder_post_ticks": peak_ticks("angles", 0, 12),
    }


def collect(archive, name, kp, anchor):
    folder = archive / name
    w = json.loads((folder / "windows.json").read_bytes())[name]
    data = json.loads((folder / "trace.json").read_bytes())["rows"]
    rows = {r["seq"]: r for r in data}
    cycles = w["cycles"]
    if len(rows) != len(data) or len(cycles) != w["completed_cycles"] + 1:
        raise ValueError("unexpected archive")
    starts = [c["windows"]["hold_first_seq"] for c in cycles]
    if not (
        starts[-1] <= anchor <= cycles[-1]["windows"]["hold_last_seq"]
        and math.hypot(*rows[anchor]["gyro_corrected"]) > 2
    ):
        raise ValueError("wrong event anchor")
    elapsed = rows[anchor]["sample_us"] - rows[starts[-1]]["sample_us"]
    for j, start in enumerate(starts, 1):
        center = min(
            range(start, cycles[j - 1]["windows"]["hold_last_seq"] + 1),
            key=lambda i: abs(
                rows[i]["sample_us"] - rows[start]["sample_us"] - elapsed
            ),
        )
        offset = rows[center]["sample_us"] - rows[start]["sample_us"] - elapsed
        if abs(offset) > 500:
            raise ValueError("unmatched time")
        z = {i: rows[center + i] for i in range(-63, 13)}
        yield {
            "trial": name,
            "P": kp,
            "cycle": j,
            "accepted": int(j <= w["completed_cycles"]),
            "center": center,
            "alignment_us": offset,
            **metrics(z),
        }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    root = parser.parse_args().archive
    records = [r for key, pair in EVENTS.items() for r in collect(root, key, *pair)]
    writer = csv.DictWriter(
        sys.stdout, fieldnames=list(records[0]), lineterminator="\n"
    )
    writer.writeheader()
    writer.writerows(records)
