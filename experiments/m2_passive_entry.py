"""Audit a passive seating interval without using future samples for the reference.

Inputs are archived feedback in bus order. Absence of motion cannot prove
foot contact. No extrapolation across gaps or count credit for reused IMU.
"""

from math import atan2, degrees, fsum, hypot, isfinite, nextafter
from statistics import median

IDS = (10, 11, 12, 13, 14, 20, 21, 22, 23, 24, 30, 31, 32, 33, 34)
MASK = (1 << 32) - 1
MAX_US = 75000
UNIT = 360 / 4095


def _integer(x):
    return type(x) is int and 0 <= x <= MASK


def _vector(row, k, n):
    v = row.get(k)
    if (
        type(v) not in (list, tuple)
        or len(v) != n
        or any(type(x) not in (float, int) or not -1e10 < x < 1e10 for x in v)
    ):
        raise ValueError("invalid_vector")
    return tuple(v)


def _unit(v):
    n = hypot(*v)
    if not isfinite(n) or not 0.9 <= n <= 1.1:
        raise ValueError("gravity")
    return tuple(x / n for x in v)


def _gap(a, b):
    return degrees(
        2
        * atan2(
            hypot(*(x - y for x, y in zip(a, b, strict=True))),
            hypot(*(x + y for x, y in zip(a, b, strict=True))),
        )
    )


def audit(motor_ids, frames):
    """Freeze a 700 ms median/mean, then check a separate 1.78 s interval.

    Returns only retrospective evidence. Require span on both device clocks
    and host time. Host receipt spacing does not prove transport latency.
    """
    if (
        type(motor_ids) not in (list, tuple)
        or tuple(motor_ids) != IDS
        or not all(_integer(x) for x in motor_ids)
    ):
        raise ValueError("motor_order")
    if type(frames) not in (list, tuple) or not frames:
        raise ValueError("missing_history")
    rows = []
    last = None
    reused = False
    cut = None
    t = u = 0
    for r in frames:
        if (
            type(r) is not dict
            or r.get("kind") != "feedback"
            or r.get("enabled") is not False
            or r.get("watchdog") is not False
            or r.get("imu_ok") is not True
            or type(r.get("mask")) is not int
            or r["mask"] != 32767
        ):
            raise ValueError("not_healthy_off")
        if any(type(i) is not int or i for i in _vector(r, "servo_errors", 15)):
            raise ValueError("alarm")
        epoch, seq, sample, imu, ns = (
            r.get(k) for k in ("epoch", "seq", "sample_us", "imu_us", "ns")
        )
        if (
            not all(_integer(k) for k in (epoch, seq, sample, imu))
            or type(ns) is not int
            or ns < 0
            or (sample - imu) & MASK >= MAX_US
        ):
            raise ValueError("clock_or_age")
        angles = _vector(r, "angles", 15)
        # Check physical endpoints before conversion to integer encoder counts.
        if any(not -2048 * UNIT - 1e-5 <= v <= 2047 * UNIT + 1e-5 for v in angles):
            raise ValueError("encoder")
        enc = tuple(2047 - round(v / UNIT) for v in angles)
        gravity = _vector(r, "fused_gravity", 3)
        g = _unit(gravity)
        gyro = _vector(r, "gyro_corrected", 3)
        repeat = False
        if last is not None:
            ep, idx, prev_s, prev_i, prev_ns, prev_g, prev_w = last
            ds, di = (sample - prev_s) & MASK, (imu - prev_i) & MASK
            if (
                ep != epoch
                or (seq - idx) & MASK != 1
                or not 0 < ds < MAX_US
                or di >= MAX_US
                or not 0 < ns - prev_ns < MAX_US * 1000
            ):
                raise ValueError("stream_gap")
            repeat = di == 0
            if repeat and (reused or gravity != prev_g or gyro != prev_w):
                raise ValueError("invalid_imu_reuse")
            t += ds
            u += di
        last = (epoch, seq, sample, imu, ns, gravity, gyro)
        reused = repeat
        host = (ns - frames[0]["ns"]) // 1000
        rows.append((enc, g, hypot(*gyro), repeat, t, u))
        if cut is None and not repeat and min(t, u, host) >= 700000:
            cut = len(rows)
    if cut is None or cut >= len(rows):
        raise ValueError("missing_future_window")
    pre = rows[:cut]
    q = tuple(round(median(c)) for c in zip(*(r[0] for r in pre), strict=True))
    g0 = [r[1] for r in pre if not r[3]]
    ref = _unit([fsum(c) / len(g0) for c in zip(*g0, strict=True)])
    # Subtract before truncating. Rounded host endpoints can grant almost
    # one microsecond of unobserved coverage across the boundary.
    elapsed = min(
        rows[-1][4] - pre[-1][4],
        rows[-1][5] - pre[-1][5],
        (frames[-1]["ns"] - frames[cut - 1]["ns"]) // 1000,
    )
    if elapsed < 1780000:
        raise ValueError("short_followup")

    def stats(items):
        width = max(max(c) - min(c) for c in zip(*(r[0] for r in items), strict=True))
        delta = max(abs(x - y) for r in items for x, y in zip(r[0], q, strict=True))
        drift = max(_gap(r[1], ref) for r in items)
        speed = max(r[2] for r in items)
        tilt = max(degrees(atan2(hypot(*r[1][:2]), -r[1][2])) for r in items)
        return {
            "samples": len(items),
            "reused_imu": sum(r[3] for r in items),
            "span_ticks": width,
            "delta_ticks": delta,
            "direction_deg": drift,
            "gyro_deg_s": speed,
            "tilt_deg": tilt,
            "within_bounds": max(width, delta) <= 11
            and drift <= nextafter(0.75, 1.0)
            and speed <= 2
            and tilt <= 10.87,
        }

    before, after = stats(pre), stats(rows[cut:])
    all_rows = stats(rows)
    return {
        "reference_end_index": cut - 1,
        "followup_us": elapsed,
        "reference": before,
        "later": after,
        "whole_window": all_rows,
        "stationary_only": all_rows["within_bounds"],
        "independent_foot_load": None,
        "transport_bound_us": None,
        "raw_acceleration_verified": False,
        "hardware_clearance": False,
        "real_acceptance": False,
    }


def candidate12_coverage(motor_ids, frames):
    """Measure available passive time on three clocks without issuing commands.

    Check a separate 700 ms interval after the frozen reference. Require a
    fresh IMU observation at both ends. Subsequent time is only a comparison
    against the simulated 40 ms handoff and 2.26 s preparation budget.
    """
    base = audit(motor_ids, frames)
    cut = base["reference_end_index"]
    start = end = None
    needed = 40_000 + 2_260_000

    def span(left, right):
        a, b = frames[left], frames[right]
        return min(
            (b["sample_us"] - a["sample_us"]) & MASK,
            (b["imu_us"] - a["imu_us"]) & MASK,
            (b["ns"] - a["ns"]) // 1000,
        )

    for i in range(cut + 1, len(frames)):
        if frames[i]["imu_us"] == frames[i - 1]["imu_us"]:
            continue
        if start is None:
            start = i
        elif span(start, i) >= 700_000:
            end = i
            break
    tail = None if end is None else span(end, len(frames) - 1)
    return {
        **base,
        "verification_start_index": start,
        "verification_end_index": end,
        "tail_us": tail,
        "required_tail_us": needed,
        "timing_covered": tail is not None and tail >= needed,
        "preparation_executed": False,
    }
