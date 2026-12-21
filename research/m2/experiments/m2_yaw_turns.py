"""Offline timing comparisons only. Joint samples do not timestamp physical motion."""

import argparse
import itertools
import json
from math import hypot
from pathlib import Path

from m2_settling import IDS, read, require

PIN = "592445a7b335ae3524febbff93cdfc3b6cb30b27cf25714b0e1431c3d639224b"
YAW = IDS.index(32)


def turns(rows):
    previous = 0
    time = 0
    for a, b in itertools.pairwise(rows):
        delta = b["q"][YAW] - a["q"][YAW]
        if delta:
            if previous * delta < 0 and b["sample"] - time <= 100000:
                yield {
                    "seq": b["seq"],
                    "time": b["sample"],
                    "held": b["held"],
                    "step": delta,
                }
            previous, time = delta, b["sample"]


def crossings(rows):
    for i in range(1, len(rows)):
        a, b = rows[i - 1 : i + 1]
        if hypot(*a["w"]) > 2 or hypot(*b["w"]) <= 2:
            continue
        rate = -sum(x * y for x, y in zip(b["g"], b["w"], strict=True)) / hypot(*b["g"])
        if abs(rate) <= 2:
            continue
        changes = set()
        for j in range(i - 1, 0, -1):
            age = b["imu"] - rows[j]["sample"]
            if age > 100000:
                break
            if age > 0:
                changes.update(
                    axis
                    for axis, x, y in zip(
                        IDS, rows[j - 1]["t"], rows[j]["t"], strict=True
                    )
                    if x != y
                )
        yield {
            "seq": b["seq"],
            "time": b["imu"],
            "held": b["held"],
            "vertical": rate,
            "targets": sorted(changes),
        }


def evaluate(name, rows):
    require(len(rows) > 2, "short hold")
    for a, b in itertools.pairwise(rows):
        require(
            b["seq"] == a["seq"] + 1
            and 0 < b["sample"] - a["sample"] == b["held"] - a["held"] <= 20000
            and 0 < b["imu"] - a["imu"] <= 20000
            and a["imu"] <= a["sample"] < b["imu"],
            "gap or overlap",
        )
    lost = next((r["seq"] for r in rows if r["lost"]), None)
    if lost is None:
        rows = rows[:-1]
    steps = list(turns(rows))
    peaks = list(crossings(rows))
    for p in peaks:
        near = min(steps, key=lambda t: abs(t["time"] - p["time"]), default=None)
        p["nearest"] = (
            None
            if near is None
            else [near["seq"], near["step"], p["time"] - near["time"]]
        )
        p["covered"] = (
            rows[0]["sample"] + 130000 <= p["time"] <= rows[-1]["sample"] - 30000
        )
    for t in steps:
        t["lags"] = [
            p["time"] - t["time"] for p in peaks if abs(p["time"] - t["time"]) <= 90000
        ]
        t["complete"] = rows[1]["imu"] + 90000 <= t["time"] <= rows[-1]["imu"] - 90000
    return {
        "name": name,
        "start": rows[0]["seq"],
        "lost": lost,
        "steps": steps,
        "peaks": peaks,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("data", type=Path)
    for name, rows in json.loads(read(parser.parse_args().data, PIN)):
        print(json.dumps(evaluate(name, rows), allow_nan=False))
