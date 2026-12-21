"""Matched historical windows around two opposing roll corrections."""

import json
import math
from itertools import groupby

from m2_hip_pulses import hip_pulses
from m2_settling import INDEX, ROOT, counts, read, require


def observation(rows, anchor):
    # Keep the reference instant at the status sample before the change is
    # echoed. Time uses actual read completion; motor actuation is unknown.
    start = rows[anchor]["sample_us"]
    local = rows[anchor - 11 : anchor + 13]
    peaks = []
    for lo, hi in [(-100000, 0), (0, 100000)]:
        section = [r for r in local if lo < r["imu_us"] - start <= hi]
        require(
            len(section) == 10
            and section[-1]["seq"] == rows[anchor]["seq"] + (10 if hi else 0),
            "window",
        )
        peak = max(section, key=lambda r: math.hypot(*r["gyro_corrected"]))
        peaks.append(
            {
                "dps": math.hypot(*peak["gyro_corrected"]),
                "xyz": peak["gyro_corrected"],
                "us": peak["imu_us"] - start,
                "seq": peak["seq"],
            }
        )
    return peaks


def analyze(rows, seq, delta):
    require(delta in (-2, 2), "sign")
    (hold,) = [
        part
        for enabled, g in groupby(rows, lambda r: r["posture_status"] == 258)
        if enabled
        for part in [list(g)]
        if part[0]["seq"] <= seq <= part[-1]["seq"]
    ]
    hip_pulses(hold)  # Full hold health, continuity, ages and joint target units.
    j = seq - hold[0]["seq"]
    require(11 <= j < len(hold) - 12, "short hold")
    ticks = [counts(r["targets"], 4095 / 360, 15) for r in hold]
    q = [counts(r["angles"], 4095 / 360, 15) for r in hold]
    target = ticks[j][:]
    require([target[v] for v in (1, 6)] == [-69, 57], "unexpected target")
    for k in (1, 6):
        target[k] += delta
    require(ticks[j + 1] == target and ticks[j + 2] == ticks[j], "wrong correction")
    pre, post = observation(hold, j)
    controls = []
    # Align non-overlapping ten-frame blocks to the chosen sample. Require
    # the same two hip feedback counts at entry and all 15 goals unchanged
    # for the preceding and following ten frames. No selection by speed.
    for i in range(j % 10, len(hold) - 12, 10):
        if i < 11 or any(q[i][a] != q[j][a] for a in (1, 6)):
            continue
        if any(v != ticks[j] for v in ticks[i - 10 : i + 11]):
            continue
        before, after = observation(hold, i)
        controls.append({"seq": hold[i]["seq"], "before": before, "after": after})
    return {
        "start": hold[0]["seq"],
        "seq": seq,
        "delta": delta,
        "before": pre,
        "after": post,
        "roll_feedback_ticks": [sorted({r[k] for r in q[j : j + 11]}) for k in (1, 6)],
        "controls": controls,
    }


def cases():
    pins = {
        p.split(ROOT.name + "/", 1)[1]: h
        for h, p in (
            line.split(maxsplit=1)
            for line in read(ROOT / "evidence.sha256", INDEX).decode().splitlines()
        )
        if ROOT.name + "/" in p
    }
    yaw = json.loads(read(ROOT / "yaw02/trace.json", pins["yaw02/trace.json"]))
    other = ROOT.parent / "m2-adaptive-20261218/powered/charge09/trace.json"
    charge = json.loads(
        read(other, "55458eb7280d43cc08da0c5ea003a2b68519109d1cf4bacfb9f6b46192b24592")
    )
    return {
        "yaw02": analyze(yaw["rows"], 8791, 2),
        "charge09": analyze(charge["rows"], 4548, -2),
    }


if __name__ == "__main__":
    print(json.dumps(cases(), indent=2, allow_nan=False))
