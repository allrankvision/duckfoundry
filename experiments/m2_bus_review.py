"""Offline validation of a single MCU-powered trial. No device access."""

import argparse
import json
import math
from itertools import groupby, pairwise
from pathlib import Path
from statistics import median

from firmware.posture_head import head_tilt_deg
from firmware.posture_routes import sole_geometry


def measure(row, legs):
    q, g = row["angles"], row["fused_gravity"]
    geo = sole_geometry(g, q, legs)
    heights = [geo[s]["center_below_trunk_mm"] for s in ("left", "right")]
    tilts = [geo[s]["tilt_deg"] for s in ("left", "right")]
    flat = max(tilts) <= 6 and geo["height_difference_mm"] <= 4
    speed = math.hypot(*row["gyro_corrected"])
    return {
        "flat": flat,
        "high": flat
        and speed <= 2
        and min(heights) >= 0.9 * 139.158
        and head_tilt_deg(g, q) <= 12,
        "low": flat and speed <= 2 and max(abs(v - 70.9) for v in heights) <= 15,
        "height_mm": sum(heights) / 2,
        "tilt_deg": tilts,
        "gap_mm": geo["height_difference_mm"],
        "error_deg": max(abs(a - b) for a, b in zip(q, row["targets"], strict=True)),
        "speed_dps": speed,
    }


def delta(b, a):
    return (b - a) & 0xFFFFFFFF


def duration(block):
    if not block:
        return 0
    return min(delta(block[-1][k], block[0][k]) for k in ("sample_us", "imu_us"))


def longest(rows, key):
    return max(
        (
            duration(list(group))
            for ok, group in groupby(rows, lambda r: r["geo"][key])
            if ok
        ),
        default=0,
    )


def analyze(on, off):
    sequence = [(k, list(g)) for k, g in groupby(on, key=lambda r: r["posture_status"])]
    byphase = dict(sequence)
    hold = byphase.get(258, [])
    steady = hold[200:] or hold
    down = byphase.get(259, [])
    speeds = [
        (a["geo"]["height_mm"] - b["geo"]["height_mm"])
        * 1000
        / delta(b["sample_us"], a["sample_us"])
        for a, b in pairwise(down)
        if delta(b["sample_us"], a["sample_us"])
    ]
    return {
        "start": on[0]["seq"],
        "end": on[-1]["seq"],
        "frames": len(on),
        "tracking_deg": max(r["geo"]["error_deg"] for r in on),
        "phases": [k for k, _ in sequence],
        "stand_us": longest(hold, "high"),
        "holding_us": duration(hold),
        "flat_us": longest(hold, "flat"),
        "median_tilt_deg": [
            median(r["geo"]["tilt_deg"][i] for r in steady) for i in range(2)
        ]
        if steady
        else None,
        "median_speed_dps": median(r["geo"]["speed_dps"] for r in steady)
        if steady
        else None,
        "descent_m_s": max(speeds, default=None),
        "seated_us": longest(byphase.get(260, []), "low"),
        "off_us": duration(off),
        "end_geometry": on[-1]["geo"],
    }


def motion_windows(on, off):
    """Audit the feedback only. No observation of load, slip or assistance."""

    def inclination(row):
        x, y, z = row["fused_gravity"]
        return math.degrees(math.atan2(math.hypot(x, y), -z))

    def tail(block, key):
        begin = len(block)
        while begin and block[begin - 1]["geo"][key]:
            begin -= 1
        return duration(block[begin:])

    for row in on:
        row["geo"]["quiet"] = row["geo"]["speed_dps"] <= 2
    high = [r for r in on if r["posture_status"] == 258]
    # Feedback is sampled before the phase decision, so the first lowering
    # and release samples also close the preceding dwell interval.
    last = next((i for i, r in enumerate(on) if r["posture_status"] == 259), None)
    seat = [r for r in on if r["posture_status"] == 260]
    closed = last is not None and on[-1]["posture_status"] == 265
    stable = high + [on[last]] if high and last is not None else []
    seated = seat + [on[-1]] if seat and closed else []
    off_window = []
    for r in off:
        m = r["geo"]
        if (
            not m["flat"]
            or inclination(r) > 12
            or m["speed_dps"] > math.degrees(1)
            or abs(m["height_mm"] - 70.9) + m["gap_mm"] / 2 > 15
        ):
            break
        off_window.append(r)
    return {
        "start_tilt_deg": inclination(on[0]),
        "last_powered_tilt_deg": inclination(on[-1]),
        "first_off_tilt_deg": inclination(off[0]) if off else None,
        "final_tilt_deg": inclination(off[-1]) if off else None,
        "max_tilt_deg": max(map(inclination, on)),
        "hold_first_seq": high[0]["seq"] if high else None,
        "hold_last_seq": high[-1]["seq"] if high else None,
        "quiet_us": longest(high, "quiet"),
        "qualified_stand_before_descent_us": tail(stable, "high"),
        "qualified_seat_before_release_us": tail(seated, "low"),
        "low_after_release_us": duration(off_window),
        "planned_release": closed,
    }


def review(folder, *, windows=False):
    legs = json.loads((folder.parent / "binding.json").read_text())["chains"]
    rows = json.loads((folder / "trace.json").read_text())["rows"]
    live = json.loads((folder / "live.json").read_text())
    words = live["words"]
    for r in rows:
        r["geo"] = measure(r, legs)
    blocks = [(k, list(g)) for k, g in groupby(rows, lambda r: r["enabled"])]
    cycles = [
        analyze(on, blocks[i + 1][1] if i + 1 < len(blocks) else [])
        for i, (k, on) in enumerate(blocks)
        if k
    ]
    if windows:
        for cycle, i in zip(
            cycles, (i for i, (k, _) in enumerate(blocks) if k), strict=True
        ):
            cycle["windows"] = motion_windows(
                blocks[i][1], blocks[i + 1][1] if i + 1 < len(blocks) else []
            )
    build = json.loads((folder / "build_id.json").read_text())
    if words[0] != build["tag"]:
        raise ValueError("mismatched MCU build")
    return {
        "frames": len(rows),
        "hold_only": build["hold_only"],
        "mcu_completed": words[5],
        "completed_cycles": 0 if build["hold_only"] else words[5],
        "fault": words[4],
        "powered_ticks": words[7],
        "prelift_frames": words[21],
        "max_task_us": words[31],
        "max_age_us": words[12],
        "overruns": words[19],
        "alarms": words[27],
        "off_reads": words[9],
        "gains_verified": words[10],
        "gains_restored": words[11],
        "clean": bool(words[14]),
        "lost": sum(delta(b["seq"], a["seq"]) != 1 for a, b in pairwise(rows)),
        "max_period_us": max(
            delta(b["sample_us"], a["sample_us"]) for a, b in pairwise(rows)
        ),
        "cycles": cycles,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folders", type=Path, nargs="+")
    parser.add_argument(
        "--windows",
        action="store_true",
        help="Include dwell intervals and tilt at power transitions",
    )
    args = parser.parse_args()
    print(
        json.dumps(
            {f.name: review(f, windows=args.windows) for f in args.folders},
            indent=2,
            allow_nan=False,
        )
    )
