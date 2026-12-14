"""Score one unbroken series against an independent observation stream.

No actuator or clearance interface. The two inputs are separately archived
streams aligned at capture time. The observer supplies measured contact and
trunk/head motion in the ground frame, including an uninterrupted review of
assistance, handling and falls. Never substitute projected sole geometry.
A host simulation may use model truth, explicitly labelled as such. Numerical
agreement cannot authenticate a device, calibration or recording.
"""

from itertools import zip_longest
from math import atan2, degrees, dist, hypot, isfinite, radians

from firmware.posture_support import SupportObservation

# Independent protocol-v1 reference. The scorer must run without a control
# package, route table, or assumptions from the online restart decision.
AGE_US = 75_000
UNIT = 360 / 4095
IDLE, RISE, HOLD, DOWN, SEAT, RELEASED, STOP, PREP, FAULT, RESTORE = range(10)
NEXT = {
    PREP: RISE,
    RISE: HOLD,
    HOLD: DOWN,
    DOWN: SEAT,
    SEAT: RESTORE,
    RESTORE: RELEASED,
    RELEASED: IDLE,
}
POWERED = (RISE, HOLD, DOWN, SEAT)


def _u32(value):
    return type(value) is int and 0 <= value < 2**32


def _delta(a, b):
    return (a - b) & 0xFFFFFFFF


def _finite(v):
    try:
        return type(v) in (int, float) and isfinite(v)
    except OverflowError:
        return False


def _vector(v, size):
    return (
        isinstance(v, (tuple, list)) and len(v) == size and all(_finite(x) for x in v)
    )


def _check(ok, why):
    if not ok:
        raise ValueError(why)


def _elapsed(first, last):
    return min(
        _delta(last[0], first[0]),
        _delta(last[1], first[1]),
        (last[2] - first[2]) // 1000,
        _delta(last[3], first[3]),
        (last[4] - first[4]) // 1000,
    )


def _sample(f, w, session, source, prev):
    _check(isinstance(f, dict) and isinstance(w, dict), "missing_stream")
    _check(f.get("kind") == "feedback", "feedback_kind")
    # Reject an observable alias. Distinct records still do not prove provenance.
    _check(f is not w and w.get("kind") != "feedback", "observer_is_feedback")
    _check(f["session"] == w["session"] == session, "session")
    _check(
        f["source"] == source
        and w["source"] == ("model" if source == "model" else "independent"),
        "source",
    )
    _check(
        all(_u32(x[k]) for x in (f, w) for k in ("seq", "epoch"))
        and (w["seq"], w["epoch"]) == (f["seq"], f["epoch"]),
        "pair",
    )
    _check(
        f["watchdog"] is False
        and f["imu_ok"] is True
        and type(f["mask"]) is int
        and f["mask"] == 32767,
        "feedback",
    )
    _check(
        isinstance(f["servo_errors"], list)
        and len(f["servo_errors"]) == 15
        and all(type(i) is int and i == 0 for i in f["servo_errors"]),
        "servo_status",
    )
    _check(
        type(f["posture_status"]) is int and 0x100 <= f["posture_status"] <= 0x109,
        "phase",
    )
    phase = f["posture_status"] - 0x100
    _check(
        phase in (*NEXT, IDLE) and f["enabled"] is (phase in POWERED), "power_or_stop"
    )
    _check(
        w["no_external_support"] is True
        and w["untouched"] is True
        and w["reset"] is False
        and w["fallen"] is False,
        "intervention_or_fall",
    )
    _check(
        all(
            type(w[k]) is bool
            for k in (
                "left_contact",
                "right_contact",
                "foot_only",
                "head_up",
                "unperturbed",
            )
        ),
        "unknown_reference",
    )
    if source == "device":
        _check(
            f["autonomous"] is True
            and w["calibrated"] is True
            and f["supervised"] is False,
            "unverified_autonomy",
        )
    sample, imu, ns, ref, stamp = (
        f["sample_us"],
        f["imu_us"],
        f["ns"],
        w["observed_us"],
        w["stamp_ns"],
    )
    _check(
        all(_u32(t) for t in (sample, imu, ref))
        and all(type(t) is int and t >= 0 for t in (ns, stamp)),
        "clock",
    )
    transport = f["transport_us"]
    _check(
        _u32(transport)
        and max(_delta(sample, imu), _delta(sample, ref)) + transport < AGE_US,
        "stale",
    )
    _check(
        0 <= ns - stamp < AGE_US * 1000
        and (source != "model" or (ns - stamp == transport * 1000 and ref == sample)),
        "observer_alignment",
    )
    if phase != HOLD:
        _check(w["unperturbed"], "unexpected_disturbance")
    clock = (sample, imu, ns, ref, stamp)
    gyro, gravity, angles = f["gyro_corrected"], f["fused_gravity"], f["angles"]
    _check(
        _vector(gyro, 3)
        and _vector(gravity, 3)
        and 0.9 <= hypot(*gravity) <= 1.1
        and _vector(angles, 15)
        and all(abs(q) <= 181 and 0 <= 2047 - round(q / UNIT) <= 4095 for q in angles),
        "sensors",
    )
    _check(degrees(atan2(hypot(*gravity[:2]), -gravity[2])) <= 12, "tilt")
    payload = tuple(gravity), tuple(gyro)
    reused = False
    if prev:
        last, epoch, seq, old, was_reused = prev
        _check(epoch == f["epoch"] and _delta(f["seq"], seq) == 1, "feedback_gap")
        _check(
            all(0 < _delta(clock[i], last[i]) < AGE_US for i in (0, 3))
            and all(0 < clock[i] - last[i] < AGE_US * 1000 for i in (2, 4)),
            "clock_gap",
        )
        reused = imu == last[1]
        _check(
            _delta(imu, last[1]) < AGE_US
            and (not reused or (not was_reused and payload == old)),
            "imu_gap",
        )
    _check(
        _vector(w["xy_m"], 2)
        and _finite(w["vz"])
        and _finite(w["trunk_m"])
        and w["trunk_m"] > 0,
        "kinematics",
    )
    left, right = w["left_fraction"], w["right_fraction"]
    _check(all(_finite(x) and x >= 0 for x in (left, right, left + right)), "load")
    both = left > 0 and right > 0 and w["left_contact"] and w["right_contact"]
    state = SupportObservation(
        both,
        w["foot_only"],
        w["no_external_support"],
        left + right,
        w["trunk_m"],
        w["vz"],
        w["head_up"],
    )
    return phase, state, (clock, f["epoch"], f["seq"], payload, reused)


def review(feedback, observations, *, source, session, seat_m=0.0709, stand_m=0.139158):
    """A veto applies to the whole sequence, including its idle tail."""
    report = {
        "source": source,
        "cycles": [],
        "blockers": [],
        "frames": 0,
        "meets_numeric_criteria": False,
        "real_acceptance": False,
        "source_authenticated": False,
        "hardware_clearance": False,
    }
    prev = phase = window = cycle = off_origin = last_pos = None
    window_xy = None
    try:
        _check(
            source in ("device", "model") and isinstance(session, str) and session,
            "identity",
        )
        _check(
            _finite(seat_m) and _finite(stand_m) and 0 < seat_m < 0.9 * stand_m,
            "reference",
        )
        for f, w in zip_longest(feedback, observations):
            report["frames"] += 1
            current, state, prev = _sample(f, w, session, source, prev)
            clock, _, seq, _, reused = prev
            high, low = state.classify(stand_m, seat_m)
            z = state.trunk_m
            if current != phase:
                if phase is None:
                    _check(current in (IDLE, PREP), "truncated_start")
                elif phase == IDLE:
                    _check(current == PREP, "missing_prep")
                    if cycle is not None:
                        _check(cycle["off_us"] >= 3000000, "early_repeat")
                else:
                    _check(NEXT.get(phase) == current, "transition")
                if current == PREP:
                    _check(abs(z - seat_m) <= 0.015, "initial_height")
                    if off_origin is not None:
                        _check(
                            dist(off_origin[:2], w["xy_m"]) <= 0.015
                            and abs(z - off_origin[2]) <= 0.015,
                            "between_cycle_shift",
                        )
                    prep_xy = tuple(w["xy_m"])
                    cycle = {
                        "start_seq": seq,
                        "preparation_samples": 0,
                        "stand_us": 0,
                        "seat_us": 0,
                        "off_us": 0,
                        "off_samples": 0,
                        "peak_descent_m_s": 0.0,
                        "min_off_foot_fraction": None,
                    }
                    report["cycles"].append(cycle)
                    first_angles = f["angles"][:]
                    off_origin = None
                if current == RISE:
                    _check(
                        cycle["preparation_samples"] >= 2, "missing_preparation_window"
                    )
                if current == HOLD:
                    _check(last_pos[0] >= 0.9 * stand_m, "rise_end_height")
                    _check(
                        any(
                            abs(a - b) > UNIT
                            for a, b in zip(
                                first_angles[:10], f["angles"][:10], strict=True
                            )
                        ),
                        "no_joint_motion",
                    )
                if current == DOWN:
                    _check(
                        cycle["stand_us"] >= 10000000 and z >= 0.9 * stand_m,
                        "short_stand",
                    )
                    down = clock
                if current == SEAT:
                    cycle["descent_us"] = _elapsed(down, clock)
                    _check(
                        abs(z - seat_m) <= 0.015 and cycle["descent_us"] > 0, "descent"
                    )
                if current == RESTORE:
                    _check(cycle["seat_us"] >= 3000000, "short_seat")
                    off_origin = (*w["xy_m"], z)
                    cycle["off_seq"] = seq
                if current not in (IDLE, RELEASED):
                    window = None
                phase = current
            if current == PREP:
                _check(
                    abs(z - seat_m) <= 0.015 and dist(prep_xy, w["xy_m"]) <= 0.015,
                    "preparation_motion",
                )
                if not reused:
                    cycle["preparation_samples"] += 1
            # Check displacement against the observer's own clock. A zero
            # velocity channel cannot hide a jump at a phase boundary.
            descent_rate = (
                (last_pos[0] - z) * 1e9 / (clock[4] - last_pos[1]) if last_pos else 0.0
            )
            if current == DOWN or (
                current == SEAT and last_pos and last_pos[2] == DOWN
            ):
                speed = max(
                    -state.vertical_speed_m_s,
                    descent_rate,
                    0.0,
                )
                cycle["peak_descent_m_s"] = max(speed, cycle["peak_descent_m_s"])
                _check(speed <= 0.10, "rapid_descent")
            xy = tuple(w["xy_m"])
            # Preserve the same 15 mm horizontal limit across transitions
            # into a stationary phase, including the first unpowered sample.
            if current in (HOLD, SEAT, RESTORE, RELEASED, IDLE) and last_pos:
                _check(dist(last_pos[3], xy) <= 0.015, "horizontal_jump")
            last_pos = z, clock[4], phase, xy
            if cycle is None:
                continue
            steady = (
                radians(hypot(*f["gyro_corrected"])) <= 1
                and abs(state.vertical_speed_m_s) <= 0.05
                and abs(descent_rate) <= 0.05
            )
            field = None
            if phase in (HOLD, SEAT):
                field = "stand_us" if phase == HOLD else "seat_us"
                if not (
                    (high if phase == HOLD else low)
                    and w["unperturbed"]
                    and steady
                    and (window is None or dist(window_xy, xy) <= 0.015)
                ):
                    # Only a continuous interval ending at the transition
                    # counts. Do not carry forward an earlier successful hold.
                    cycle[field] = 0
                    window = field = None
            if phase in (RESTORE, RELEASED, IDLE):
                _check(low and w["unperturbed"], "off_support")
                _check(steady, "off_motion")
                _check(
                    dist(off_origin[:2], w["xy_m"]) <= 0.015
                    and abs(z - off_origin[2]) <= 0.015,
                    "off_drift",
                )
                cycle["off_samples"] += 1
                old = cycle["min_off_foot_fraction"]
                cycle["min_off_foot_fraction"] = (
                    state.ground_weight_fraction
                    if old is None
                    else min(old, state.ground_weight_fraction)
                )
                field = "off_us"
                cycle["end_seq"] = seq
            if field and not reused:
                if window is None:
                    window, window_xy = clock, xy
                cycle[field] = _elapsed(window, clock)
        _check(
            phase == IDLE and cycle and cycle["off_us"] >= 3000000, "incomplete_release"
        )
        _check(len(report["cycles"]) >= 5, "short_series")
        report["meets_numeric_criteria"] = True
    except (ValueError, TypeError, IndexError, KeyError, OverflowError) as exc:
        report["blockers"].append(
            str(exc) if isinstance(exc, ValueError) else "malformed_stream"
        )
        report["first_failure_index"] = max(0, report["frames"] - 1)
    return report
