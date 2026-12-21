"""Offline sensitivity of archived Z gyro fits to unknown acquisition time."""
import argparse
import json
from pathlib import Path

import numpy as np

from m2_yaw_turns import PIN, read, require

LOW = np.arange(24, 31)
HIGH = 100 - LOW
EPS = 1e-10


def clocks(end_us):
    """Build whole-hold grids. No candidate may sample after its software read."""
    t = np.asarray(end_us)
    require(t.ndim == 1 and t.dtype.kind in "iu" and t.size >= 100, "timestamps")
    t = t.astype(np.int64)
    require(np.all((0 <= t) & (t <= 0xffffffff)), "unwrapped MCU time required")
    require(np.all(np.diff(t) > 0), "repeated or reversed IMU read")
    regular = np.arange(len(t)) * 10000
    grid = regular + np.min(t - regular)
    jitter = t - grid
    candidates = dict(read=t, uniform=grid, mirror=grid-jitter,
                      paired73=grid-jitter*(27/73))
    for stamp in candidates.values():
        require(np.all(stamp <= t) and np.all(np.diff(stamp) > 0), "invalid acquisition order")
    return candidates


def residuals(us, gyro):
    t = (us - us[0]) * 1e-6
    y = gyro - np.mean(gyro)
    energy = y @ y
    require(np.isfinite(energy) and energy > 0, "zero or invalid gyro energy")
    phase = 2*np.pi*np.outer(np.concatenate((LOW, HIGH)), t)
    basis = np.stack((np.ones_like(phase), np.sin(phase), np.cos(phase)), axis=-1)
    q, r = np.linalg.qr(basis)
    require(np.min(np.abs(np.diagonal(r, axis1=1, axis2=2))) > 1e-8, "singular fit")
    error = energy - np.sum((q.transpose(0, 2, 1) @ y)**2, axis=1)
    low, high = np.split(np.maximum(0, error), 2)
    return dict(energy=float(energy), hz27=float(low[3]), hz73=float(high[3]),
                low=float(low.min()), high=float(high.min()))


def compare(rows, left, right):
    energy = sum(r["energy"] for r in rows)
    gaps = [(r[right] - r[left])/r["energy"] for r in rows]
    return dict(delta=sum(r[right]-r[left] for r in rows)/energy,
                prefer_low=sum(d > EPS for d in gaps),
                prefer_high=sum(d < -EPS for d in gaps))


def analyze(name, rows):
    require(name in {"diag01", "diag02", "yaw01", "yaw02", "charge10", "charge12", "charge15"},
            "unknown or isolated batch")
    require(len(rows) > 1050 and all(r["seq"] == rows[0]["seq"]+i
                                   for i, r in enumerate(rows)), "hold discontinuity")
    require(all(a["imu"] < b["imu"] for a, b in zip(rows, rows[1:])),
            "repeated or reversed hold timestamp")
    selected = rows[50:1050]
    times = clocks([r["imu"] for r in selected])
    gyro = np.array([r["w"][2] for r in selected], dtype=float)
    stats = {}
    for label, stamps in times.items():
        scores = [residuals(stamps[i:i+100], gyro[i:i+100]) for i in range(0, 1000, 100)]
        stats[label] = dict(delay_span_us=float(np.ptp(times["read"] - stamps)),
                            pair=compare(scores, "hz27", "hz73"),
                            bands=compare(scores, "low", "high"), windows=scores)
    # 27*t_read + 73*t_paired is 100*t_grid. With t in seconds this
    # advances by exactly one turn per sample, regardless of the gyro values.
    for a, b in zip(stats["read"]["windows"], stats["paired73"]["windows"], strict=True):
        require(abs(a["hz27"]-b["hz73"]) < EPS*a["energy"], "alias witness failed")
    return dict(batch=name, start=rows[0]["seq"], stats=stats, hardware_clearance=False)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    for name, rows in json.loads(read(parser.parse_args().archive, PIN)):
        print(json.dumps(analyze(name, rows), allow_nan=False))
