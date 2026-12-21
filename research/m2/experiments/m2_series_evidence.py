"""Score one unbroken series against an independent observation stream.

No actuator or clearance interface. The two inputs are separately archived
streams aligned at capture time. The observer supplies measured contact and
trunk/head motion in the ground frame, including an uninterrupted review of
assistance, handling and falls. Never substitute projected sole geometry.
A host simulation may use model truth, explicitly labelled as such. Numerical
agreement cannot authenticate a device, calibration or recording.

For device data, observed_us and stamp_ns date the independent ground pose
in MCU and host time. load_observed_us and load_stamp_ns date the paired
left/right foot measurements on those clocks. pose_seq and load_seq are
native unsigned sample counters, not the feedback pairing key. Keep both
calibration IDs fixed. A reviewed video interval [video_start_ns, video_end_ns)
on the host clock can cover several feedback samples. Its video_frame is
the original first frame number. Never synthesize extra sensor samples by
copying video frames. Retain the original streams for independent review.
"""

from itertools import zip_longest
from math import atan2, degrees, dist, hypot, isfinite, radians

from firmware.posture_support import SupportObservation

# Independent protocol-v1 reference. The scorer must run without a control
# package, route table, or assumptions from the online restart decision.
AGE_US = 75_000
CLOCK_DISAGREEMENT_NS = 10_000_000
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
    duration = min(
        _delta(last[0], first[0]),
        _delta(last[1], first[1]),
        (last[2] - first[2]) // 1000,
        _delta(last[3], first[3]),
        (last[4] - first[4]) // 1000,
    )
    if len(first) == 5:
        return duration
    # Device dwell must also be observed on the foot-load clocks.
    return min(duration, _delta(last[5], first[5]), (last[6] - first[6]) // 1000)


def _device_clock(clock, f, w):
    return (*clock, w["load_observed_us"], w["load_stamp_ns"],
            f["ns"] - f["transport_us"] * 1000)


def _common_dwell(first, last):
    """Clip independent observation intervals to the sampled phase on each clock."""
    span = _elapsed(first, last)
    if len(first) == 5:
        return span
    # The phase sample is the latest MCU start: all three sensor ages
    # were checked against that sample. Subtract ages before clamping, so
    # a reading before phase entry cannot wrap into a long interval.
    mcu = _delta(last[0], first[0]) - max(_delta(last[0], last[i]) for i in (1, 3, 5))
    # Receipt time is later than acquisition. Compare the mapped sampling
    # instant to the native pose/load timestamps, never to raw MCU ticks.
    host = min(last[4], last[6], last[7]) - max(first[4], first[6], first[7])
    return max(0, min(span, mcu, host // 1000))


def _device_measurements(f, w, previous):
    """Validate acquisition claims, independently of nominal feedback timing."""
    _check(
        w.get("assisted") is False
        and w.get("manual_repositioned") is False
        and w.get("occluded") is False
        and w.get("camera_ok") is True
        and f.get("camera_ok", True) is True
        and f.get("occluded", False) is False
        and f.get("assisted", False) is False
        and f.get("manual_repositioned", False) is False,
        "unverified_observation",
    )
    calibration = w.get("pose_calibration_id"), w.get("load_calibration_id")
    _check(
        w.get("load_source") == "calibrated_feet"
        and all(isinstance(key, str) and key.strip() for key in calibration),
        "measurement_source",
    )
    pose, load = w.get("pose_seq"), w.get("load_seq")
    ref, stamp = w.get("load_observed_us"), w.get("load_stamp_ns")
    _check(
        all(_u32(v) for v in (pose, load, ref)) and type(stamp) is int and stamp >= 0,
        "measurement_clock",
    )
    age = f["transport_us"] + _delta(f["sample_us"], ref)
    delay = f["ns"] - stamp
    _check(
        age < AGE_US
        and 0 <= delay < AGE_US * 1000
        and abs(delay - age * 1000) < CLOCK_DISAGREEMENT_NS,
        "load_alignment",
    )
    video = w.get("video_frame"), w.get("video_start_ns"), w.get("video_end_ns")
    frame, start, end = video
    sample_ns = f["ns"] - f["transport_us"] * 1000
    _check(
        all(type(v) is int and v >= 0 for v in video)
        and start <= sample_ns < end
        and end - start < AGE_US * 1000,
        "video_coverage",
    )
    if previous is not None:
        ids, old_pose, old_load, old_ref, old_stamp, old_video, old_sample_ns = previous
        _check(ids == calibration, "calibration_changed")
        _check(0 < sample_ns - old_sample_ns < AGE_US * 1000, "sample_mapping_gap")
        _check(
            0 < _delta(pose, old_pose) < 2**31
            and 0 < _delta(load, old_load) < 2**31
            and 0 < _delta(ref, old_ref) < AGE_US
            and 0 < stamp - old_stamp < AGE_US * 1000,
            "measurement_reuse_or_gap",
        )
        # Review adjacent native intervals without assigning the same
        # frame a new timestamp when feedback runs faster than video.
        _check(
            video == old_video or (frame > old_video[0] and start == old_video[2]),
            "video_discontinuity",
        )
    return calibration, pose, load, ref, stamp, video, sample_ns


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
        and w["fallen"] is False
        and w.get("assisted", False) is False
        and w.get("occluded", False) is False
        and w.get("camera_ok", True) is True,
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
    if source == "device":
        # Both observations are mapped to the host and sample time bases.
        # A disagreement of a full acquisition period loses frame identity.
        expected_ns = (transport + _delta(sample, ref)) * 1000
        _check(
            abs(ns - stamp - expected_ns) < CLOCK_DISAGREEMENT_NS, "clock_disagreement"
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
    _check(
        (not left or w["left_contact"]) and (not right or w["right_contact"]),
        "contact_disagreement",
    )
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
    """A veto applies to the whole sequence, including its idle tail.

    Numerical model results can include prescribed preparation. Only mark a
    free simulation when every observation explicitly reports free integration.
    Neither the label nor this check proves provenance.
    """
    report = {
        "source": source,
        "cycles": [],
        "blockers": [],
        "frames": 0,
        "meets_numeric_criteria": False,
        "free_model_candidate": False,
        "real_acceptance": False,
        "source_authenticated": False,
        "hardware_clearance": False,
    }
    prev = phase = window = cycle = off_origin = last_pos = None
    measurements = None
    window_xy = None
    previous_angles = None
    free_model = source == "model"
    try:
        _check(
            source in ("device", "model")
            and isinstance(session, str)
            and session.strip(),
            "identity",
        )
        _check(
            _finite(seat_m) and _finite(stand_m) and 0 < seat_m < 0.9 * stand_m,
            "reference",
        )
        for f, w in zip_longest(feedback, observations):
            report["frames"] += 1
            current, state, prev = _sample(f, w, session, source, prev)
            free_model = free_model and w.get("free_dynamics") is True
            clock, _, seq, _, reused = prev
            if source == "device":
                measurements = _device_measurements(f, w, measurements)
                clock = _device_clock(clock, f, w)
            high, low = state.classify(stand_m, seat_m)
            z = state.trunk_m
            bearing = state.both_feet and state.ground_weight_fraction >= 0.9
            xy = tuple(w["xy_m"])
            if last_pos:
                _check(dist(last_pos[3], xy) <= 0.015, "horizontal_jump")
                # Check continuity at both edges of RISE as well as in motion.
                # These coarse consistency limits are not an actuator model.
                _check(
                    max(
                        abs(x - y)
                        for x, y in zip(f["angles"], previous_angles, strict=True)
                    )
                    <= 6,
                    "powered_joint_jump"
                    if current in POWERED
                    else "unpowered_joint_jump",
                )
                if current in (RISE, HOLD, SEAT):
                    _check(abs(z - last_pos[0]) <= 0.015, "vertical_jump")
            previous_angles = tuple(f["angles"])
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
                    repeat_origin = off_origin
                    transferred = repeat_origin is not None
                    cycle = {
                        "start_seq": seq,
                        "preparation_samples": 0,
                        "stand_us": 0,
                        "seat_us": 0,
                        "off_us": 0,
                        "off_samples": 0,
                        "imu_interruptions": {},
                        "peak_descent_m_s": 0.0,
                        "middle_descent_us": None,
                        "min_off_foot_fraction": None,
                    }
                    report["cycles"].append(cycle)
                    if source == "device":
                        cycle["common_dwell_us"] = dict(stand_us=0, seat_us=0, off_us=0)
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
                    descent_low = z
                    upper_crossing = None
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
            if current == PREP and repeat_origin is not None:
                _check(
                    low
                    and dist(repeat_origin[:2], xy) <= 0.015
                    and abs(z - repeat_origin[2]) <= 0.015
                    and abs(descent_rate) <= 0.05
                    and radians(hypot(*f["gyro_corrected"])) <= 1,
                    "repeat_preparation",
                )
            if current == RISE:
                # A deep initial seat may still be supported by the trunk.
                # Once the body exits that zone it must stay on both feet.
                transferred = transferred or z > seat_m + 0.015
                _check(not transferred or bearing, "rise_support")
            if current == DOWN or (
                current == SEAT and last_pos and last_pos[2] == DOWN
            ):
                _check(bearing, "descent_support")
                speed = max(
                    abs(state.vertical_speed_m_s),
                    abs(descent_rate),
                )
                cycle["peak_descent_m_s"] = max(speed, cycle["peak_descent_m_s"])
                _check(speed <= 0.10, "rapid_descent")
                descent_low = min(descent_low, z)
                _check(
                    descent_low >= seat_m - 0.015 and z - descent_low <= 0.015,
                    "descent_reversal",
                )
                # Report actual travel separately from waiting in DOWN.
                progress = (stand_m - z) / (stand_m - seat_m)
                if progress >= 0.2 and upper_crossing is None:
                    upper_crossing = clock
                if progress >= 0.8 and cycle["middle_descent_us"] is None:
                    cycle["middle_descent_us"] = _elapsed(upper_crossing, clock)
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
                    if source == "device":
                        cycle["common_dwell_us"][field] = 0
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
            if field and reused:
                # Skipping only this update would credit the entire gap on
                # the next fresh timestamp, including a previously met dwell.
                event = cycle["imu_interruptions"].setdefault(field, {"count": 0})
                event["count"] += 1
                event["last_seq"] = seq
                cycle[field] = 0
                if source == "device":
                    cycle["common_dwell_us"][field] = 0
                window = None
            elif field:
                if window is None:
                    window, window_xy = clock, xy
                cycle[field] = _elapsed(window, clock)
                if source == "device":
                    cycle["common_dwell_us"][field] = _common_dwell(window, clock)
        _check(
            phase == IDLE and cycle and cycle["off_us"] >= 3000000, "incomplete_release"
        )
        _check(len(report["cycles"]) >= 5, "short_series")
        report["meets_numeric_criteria"] = True
        report["free_model_candidate"] = free_model
    except (ValueError, TypeError, IndexError, KeyError, OverflowError) as exc:
        report["blockers"].append(
            str(exc) if isinstance(exc, ValueError) else "malformed_stream"
        )
        report["first_failure_index"] = max(0, report["frames"] - 1)
    return report
