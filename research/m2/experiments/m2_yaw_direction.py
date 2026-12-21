"""Historical yaw reversals. Descriptive only, uses future observations."""

import argparse
import json
from math import hypot, isfinite, sqrt
from pathlib import Path
from statistics import fmean

from m2_yaw_turns import PIN, evaluate, read, require

SHIFTS = (-5, -1, 0, 1, 5)


def extract(name, rows, shift):
    require(shift in SHIFTS, "shift")
    info = evaluate(name, rows)
    if info["lost"] is None:
        rows = rows[:-1]
    events = []
    for turn in info["steps"]:
        if not turn["complete"] or turn["held"] < 200000:
            continue
        i = turn["seq"] - rows[0]["seq"]
        # imu[i] <= sample[i] < imu[i+1]. No reconstruction across gaps.
        cut = i + shift
        require(cut >= 2 and cut + 3 < len(rows), "short flank")
        window = rows[cut - 2 : cut + 4]
        signed = []
        for r in window:
            g, w = r["g"], r["w"]
            require(
                len(g) == len(w) == 3
                and all(map(isfinite, (*g, *w)))
                and hypot(*g) > 0,
                "imu",
            )
            signed.append(-sum(x * y for x, y in zip(g, w, strict=True)) / hypot(*g))
        events.append(
            {
                "batch": name,
                "start": info["start"],
                "seq": turn["seq"],
                "down": turn["step"] < 0,
                "late": turn["held"] >= 2500000,
                "target_change": any(r["t"] != window[0]["t"] for r in window),
                "dt": [r["imu"] - turn["time"] for r in window],
                "wave": signed,
                "rms": [sqrt(fmean(x * x for x in signed))],
            }
        )
    return events


def score(events, batch, field):
    train = [e for e in events if e["batch"] != batch]
    test = [e for e in events if e["batch"] == batch]
    require(test and field in ("rms", "wave"), "empty test or field")
    means = {}
    for group in (True, False, None):
        vals = [e[field] for e in train if group is None or e["down"] == group]
        require(vals, "unseen direction")
        means[group] = [fmean(c) for c in zip(*vals, strict=True)]

    def mse(by_direction):
        return fmean(
            (a - b) ** 2
            for e in test
            for a, b in zip(
                e[field], means[e["down"] if by_direction else None], strict=True
            )
        )

    base, split = mse(False), mse(True)
    return {
        "pooled_mse": base,
        "direction_mse": split,
        "skill": 1 - split / base if base else None,
    }


def by_batch(events):
    return {
        name: {field: score(events, name, field) for field in ("rms", "wave")}
        for name in sorted({e["batch"] for e in events})
    }


def compare(holds, shift):
    events = []
    empty = []
    for name, rows in holds:
        found = extract(name, rows, shift)
        if not found:
            empty.append([name, rows[0]["seq"]])
        events.extend(found)
    keys = {(e["batch"], e["start"], e["seq"]) for e in events}
    require(events and len(keys) == len(events), "no events or repeated hold")
    fixed = [e for e in events if not e["target_change"]]
    late = [e for e in events if e["late"]]
    return {
        "shift": shift,
        "events": events,
        "empty": empty,
        "scores": by_batch(events),
        "fixed": by_batch(fixed),
        "late": by_batch(late),
        "hardware_clearance": False,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("data", type=Path)
    holds = json.loads(read(parser.parse_args().data, PIN))
    for shift in SHIFTS:
        print(json.dumps(compare(holds, shift), allow_nan=False))
