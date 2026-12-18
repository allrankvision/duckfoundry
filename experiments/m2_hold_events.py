"""Describe gyro bursts from a powered trace, without resimulating or rescoring it."""

import argparse
import csv
import json
import math
import sys
from itertools import groupby, pairwise
from pathlib import Path


def describe(rows):
    """One continuous enabled holding interval, using unwrapped microseconds."""
    if not rows:
        raise ValueError("empty hold")
    for r in rows:
        if (
            not r["enabled"]
            or r["posture_status"] != 258
            or r["mask"] != 32767
            or r["watchdog"]
            or not r["imu_ok"]
            or any(r["servo_errors"])
            or not 0 <= r["sample_us"] - r["imu_us"] <= 20000
            or len(r["gyro_corrected"]) != 3
            or len(r["targets"]) != 15
            or not all(math.isfinite(v) for v in (*r["gyro_corrected"], *r["targets"]))
        ):
            raise ValueError("invalid holding observation")
    for a, b in pairwise(rows):
        if b["seq"] != a["seq"] + 1 or any(
            not 0 < b[k] - a[k] <= 20000 for k in ("sample_us", "imu_us")
        ):
            raise ValueError("discontinuous hold")
    t = [r["sample_us"] - rows[0]["sample_us"] for r in rows]
    if t[-1] < 2500000:
        raise ValueError("short hold")
    rate = [math.hypot(*r["gyro_corrected"]) for r in rows]
    # 12.5 s to qualify, 10 s continuous required. A diagnostic window
    # relative to first reported hold, never a replacement for MCU time.
    hits = [i for i, v in enumerate(rate) if v > 2 and t[i] < 12500000]
    late = [i for i in hits if t[i] >= 2500000]
    result = {
        "late_frames": len(late),
        "onset_ms": None,
        "last_ms": None,
        "peak_dps": None,
        "previous_target_ms": None,
        "next_target_ms": None,
    }
    if not late:
        return result
    # Include earlier crossings from the same burst if it straddles 2.5 s.
    # 100 ms is an analysis parameter, unrelated to any control threshold.
    bursts = []
    for i in hits:
        if not bursts or t[i] - t[bursts[-1][-1]] > 100000:
            bursts.append([])
        bursts[-1].append(i)
    event = next(b for b in bursts if late[0] in b)
    onset = t[event[0]]
    # targets in row N reflect the decision at N-1. Keep observed row
    # timestamps here, including the sign, without inferring motor latency.
    shifts = [
        t[i] - onset
        for i in range(1, len(rows))
        if rows[i]["targets"] != rows[i - 1]["targets"]
    ]

    def ms(dt):
        return None if dt is None else dt / 1000

    result.update(
        onset_ms=ms(onset),
        last_ms=ms(t[event[-1]]),
        peak_dps=round(max(rate[i] for i in event), 3),
        previous_target_ms=ms(max((s for s in shifts if s <= 0), default=None)),
        next_target_ms=ms(min((s for s in shifts if s > 0), default=None)),
    )
    return result


def report(folder):
    rows = json.loads((folder / "trace.json").read_bytes())["rows"]
    cycle = 0
    for enabled, block in groupby(rows, key=lambda r: r["enabled"]):
        if not enabled:
            continue
        cycle += 1
        hold = [r for r in block if r["posture_status"] == 258]
        if hold:
            yield {"trial": folder.name, "cycle": cycle, **describe(hold)}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folders", nargs="+", type=Path)
    records = [r for folder in parser.parse_args().folders for r in report(folder)]
    if not records:
        parser.error("no holds")
    writer = csv.DictWriter(
        sys.stdout, fieldnames=list(records[0]), lineterminator="\n"
    )
    writer.writeheader()
    writer.writerows(records)
