"""Offline case comparisons. Windows are exploratory and share trials."""

import json
from math import hypot

from m2_settling import IDS, INDEX, ROOT, counts, read, require
from m2_stand_deadline import run as replay


def records(c, rows):
    origin = rows[c["fade"][0] - rows[0]["seq"]]["sample_us"] - c["fade"][1]
    series = []
    for r in rows:
        if not c["start"] <= r["seq"] < c["fade"][0] or r["posture_status"] != 258:
            continue
        require(r["enabled"] and r["imu_us"] <= r["sample_us"], "invalid sample")
        t = r["sample_us"] - origin
        if series:
            last = series[-1]
            require(
                0 < t - last["t"] <= 20000
                and r["seq"] == last["seq"] + 1
                and r["imu_us"] >= last["imu"],
                "gap",
            )
        series.append(
            {
                "seq": r["seq"],
                "t": t,
                "imu": r["imu_us"],
                "read": r["sample_us"],
                "speed": hypot(*r["gyro_corrected"]),
                **{k: counts(r[k], 4095 / 360, 15) for k in ("angles", "targets")},
            }
        )
    require(series and 0 <= series[0]["t"] < 20000, "missing start")
    return series


def window(series, i, span):
    # Exclude contemporaneous encoder readings. Bound by reported clocks,
    # not inferred exposure time or bus wire times.
    now = series[i]
    begin = now["imu"] - span
    require(begin > series[0]["read"], "short history")
    events = []
    for j in range(i - 1, 0, -1):
        a, b = series[j - 1], series[j]
        if b["read"] < begin:
            break
        if b["read"] >= now["imu"]:
            continue
        for key in ("angles", "targets"):
            for axis, x, y in zip(IDS, a[key], b[key], strict=True):
                if x != y:
                    events.append([now["imu"] - b["read"], key, axis, y - x])
    return {
        "seq": now["seq"],
        "t": now["t"],
        "speed": now["speed"],
        "events": events[::-1],
    }


def axes(w, key="angles"):
    return sorted({e[2] for e in w["events"] if e[1] == key})


def screen(events, lead):
    return any(
        key == "angles" and axis in (14, 32) and age >= lead
        for age, key, axis, _ in events
    )


def run():
    pins = {
        p.split(ROOT.name + "/", 1)[1]: h
        for h, p in (
            line.split(maxsplit=1)
            for line in read(ROOT / "evidence.sha256", INDEX).decode().splitlines()
        )
        if ROOT.name + "/" in p
    }
    cycles = replay()
    data = {}
    for c in cycles:
        path = c["name"] + "/trace.json"
        if path not in data:
            data[path] = json.loads(read(ROOT / path, pins[path]))["rows"]
        c["series"] = records(c, data[path])
    comparisons = []
    for c in cycles:
        if "lost" not in c:
            continue
        group = []
        for other in [c] + [o for o in cycles if "lost" not in o]:
            r = other["series"]
            i = min(range(len(r)), key=lambda j: abs(r[j]["t"] - c["lost"]["held_us"]))
            require(abs(r[i]["t"] - c["lost"]["held_us"]) <= 6000, "unmatched clock")
            if c is other:
                require(
                    r[i]["seq"] == c["lost"]["seq"] and r[i]["speed"] > 2, "wrong frame"
                )
            group.append(window(r, i, 100000))
        comparisons.append(group)
    return {"matched": comparisons, "trials": summarize(cycles)}


def summarize(cycles):
    """Keep the original screening windows fixed across recording batches."""
    # Cover every new crossing after the deadline can no longer be recovered.
    # For specificity, count all pre-fade samples with the same history.
    trials = []
    for c in cycles:
        r = c["series"]
        stats = {}
        crossings = []
        flags = {lag: [0, 0] for lag in (0, 20000, 50000)}
        for i, b in enumerate(r):
            if b["t"] < 2500000 or r[i - 1]["speed"] > 2:
                continue
            w = window(r, i, 100000)
            key = "target" if axes(w, "targets") else str(axes(w))
            bucket = stats.setdefault(key, [0, 0])
            bucket[0] += 1
            for lag, values in flags.items():
                if screen(w["events"], lag):
                    values[0] += 1
                    values[1] += int(b["speed"] > 2)
            if b["speed"] > 2:
                bucket[1] += 1
                crossings.append(w)
        trials.append(
            {
                "name": c["name"],
                "start": c["start"],
                "stats": stats,
                "flags": flags,
                "crossings": crossings,
            }
        )
    return trials


if __name__ == "__main__":
    print(json.dumps(run()))
