"""Additional offline M2 qualification check. Never grants motion clearance.

Keep the complete independent series review. In each hold, require a terminal
uninterrupted stable interval which reached ten seconds before the MCU deadline.
A frame can supply hold_elapsed_us on entry (time since the scheduled boundary).
Otherwise bracket that boundary between the preceding rise and first hold ticks.
For device records, only credit the common portion of phase, pose and load
observations. Keep the generic per-stream durations for comparison.
"""

from itertools import groupby
from math import dist, hypot

import m2_series_evidence as base

DURATION = 10_000_000
CUTOFF = 12_500_000


def _hold(rows, prior, source, stand_m):
    start = qualified = anchor = None
    first = rows[0][0]
    origin = first["sample_us"]
    span = base._delta(origin, prior[0]["sample_us"])
    low, high = 0, span - 1
    dwell = 0
    last_bad = None
    last_reused = None
    last_tick = 0
    for i, (f, w) in enumerate(rows):
        elapsed = base._delta(f["sample_us"], origin)
        base._check(i == 0 or elapsed > last_tick, "hold_clock")
        last_tick = elapsed
        if "hold_elapsed_us" in f:
            age = f["hold_elapsed_us"]
            base._check(
                type(age) is int and low <= age - elapsed <= high,
                "hold_origin",
            )
            low = high = age - elapsed
        pf, pw = prior
        prior = f, w
        speed = hypot(*f["gyro_corrected"])
        if speed > 2:
            last_bad = f["seq"]
        dz = abs(w["trunk_m"] - pw["trunk_m"]) * 1e9 / (w["stamp_ns"] - pw["stamp_ns"])
        steady = (
            speed <= 2
            and w["foot_only"]
            and w["head_up"]
            and w["unperturbed"]
            and w["left_fraction"] > 0
            and w["right_fraction"] > 0
            and w["left_fraction"] + w["right_fraction"] >= 0.9
            and w["trunk_m"] >= 0.9 * stand_m
            and abs(w["vz"]) <= 0.05
            and dz <= 0.05
            and (anchor is None or dist(anchor, w["xy_m"]) <= 0.015)
        )
        reused = pf["imu_us"] == f["imu_us"]
        if reused:
            last_reused = f["seq"]
        if not steady or reused:
            dwell = 0
            start = qualified = anchor = None
            continue
        clock = (f["sample_us"], f["imu_us"], f["ns"], w["observed_us"], w["stamp_ns"])
        if source == "device":
            clock = base._device_clock(clock, f, w)
        if start is None:
            start = clock
            anchor = tuple(w["xy_m"])
        dwell = base._common_dwell(start, clock)
        if qualified is None and dwell >= DURATION:
            qualified = elapsed
    bounds = None if qualified is None else [qualified + low, qualified + high]
    if bounds is None:
        reason = "short_stable_window"
    elif bounds[0] >= CUTOFF:
        reason = "stand_deadline"
    elif bounds[1] >= CUTOFF:
        reason = "uncertain_hold_origin"
    else:
        reason = None
    return {
        "first_seq": first["seq"],
        "terminal_stable_us": dwell,
        "last_rate_over_seq": last_bad,
        "last_reused_seq": last_reused,
        "qualification_us": bounds,
        "blocker": reason,
    }


def review(feedback, observations, *, source, session, seat_m=0.0709, stand_m=0.139158):
    """Review finite archived streams. Never count late recovery or reused IMU time."""
    f, w = list(feedback), list(observations)
    report = base.review(
        f, w, source=source, session=session, seat_m=seat_m, stand_m=stand_m
    )
    report["stand_audits"] = []
    report["generic_numeric_criteria"] = report["meets_numeric_criteria"]
    if not report["meets_numeric_criteria"]:
        return report
    return _windows(report, f, w, source, stand_m)


def model_prefix(feedback, observations, *, session, completed):
    """Veto a simulated repeat at the idle boundary. No device path or grant.

    Replay the entire prefix, including transitions between consecutive rounds.
    short_series alone establishes an intact *generic* prefix. It does not
    establish timely standing or a free model. Preserve the five-round minimum.
    """
    f, w = list(feedback), list(observations)
    report = base.review(f, w, source="model", session=session)
    if report["blockers"] == ["short_series"]:
        report["stand_audits"] = []
        _windows(report, f, w, "model", 0.139158)
        if any(row.get("free_dynamics") is not True for row in w):
            report["blockers"].append("not_free_model")
    if (type(completed) is not int or not 1 <= completed < 5
            or len(report["cycles"]) != completed):
        report["blockers"].append("repeat_count")
    return {
        "veto": report["blockers"] != ["short_series"],
        "blockers": report["blockers"],
        "stand_audits": report.get("stand_audits", []),
        "hardware_clearance": False,
    }


def _windows(report, f, w, source, stand_m):
    try:
        prev = None
        for holding, group in groupby(
            zip(f, w, strict=True), lambda p: p[0]["posture_status"] == 0x102
        ):
            chunk = list(group)
            if holding:
                audit = _hold(chunk, prev, source, stand_m)
                report["stand_audits"].append(audit)
                if audit["blocker"]:
                    report["blockers"].append(audit["blocker"])
            prev = chunk[-1]
        base._check(len(report["stand_audits"]) == len(report["cycles"]), "hold_count")
        if source == "device":
            for cycle in report["cycles"]:
                for field, reason in (("seat_us", "short_seat_overlap"),
                                      ("off_us", "short_off_overlap")):
                    if cycle["common_dwell_us"][field] < 3_000_000:
                        report["blockers"].append(reason)
    except (
        ValueError,
        TypeError,
        IndexError,
        KeyError,
        OverflowError,
        ZeroDivisionError,
    ) as exc:
        report["blockers"].append(
            str(exc) if isinstance(exc, ValueError) else "malformed_hold"
        )
    if report["blockers"]:
        report["meets_numeric_criteria"] = report["free_model_candidate"] = False
    return report


def main():
    import argparse
    import json
    from pathlib import Path

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("feedback", type=Path, help="Archived feedback JSON array")
    parser.add_argument(
        "observations", type=Path, help="Independent observation JSON array"
    )
    parser.add_argument("--source", choices=("device", "model"), required=True)
    parser.add_argument("--session", required=True)
    args = parser.parse_args()
    report = review(
        json.loads(args.feedback.read_bytes()),
        json.loads(args.observations.read_bytes()),
        source=args.source,
        session=args.session,
    )
    print(json.dumps(report, allow_nan=False, indent=2))
    return 0 if report["meets_numeric_criteria"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
