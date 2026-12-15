"""Five-cycle synthetic streams. The scorer never attests to their provenance."""

import hashlib
import json
from pathlib import Path

import m2_series_evidence as scorer
import test_m2_series_evidence as fixture


def main():
    f0, w0 = zip(*fixture.samples())
    S = fixture.start
    L = fixture.LENGTH
    D = S(fixture.DESCEND)
    H = S(fixture.HOLD)
    R = S(fixture.RISE)
    T = S(fixture.SEAT)
    NONE = {
        "left_contact": False,
        "right_contact": False,
        "left_fraction": 0.0,
        "right_fraction": 0.0,
        "foot_only": False,
    }
    result = {}

    def test(
        name,
        a=0,
        b=None,
        *,
        feed=None,
        observe=None,
        mutate=None,
        device=False,
        session=fixture.SESSION,
    ):
        rows, obs = list(f0), list(w0)
        if device:
            rows = [
                dict(x, source="device", supervised=False, autonomous=True)
                for x in rows
            ]
            obs = [dict(x, source="independent", calibrated=True) for x in obs]
        if b is None:
            b = a + 1
        for i in range(a, b):
            f, w = rows[i].copy(), obs[i].copy()
            f.update(feed or {})
            w.update(observe or {})
            if mutate:
                mutate(i, f, w)
            rows[i] = f
            obs[i] = w
        r = scorer.review(
            rows, obs, source="device" if device else "model", session=session
        )
        assert (
            not r["real_acceptance"]
            and not r["source_authenticated"]
            and not r["hardware_clearance"]
        )
        result[name] = {
            "numeric": r["meets_numeric_criteria"],
            "blockers": r["blockers"],
            "frames": r["frames"],
            "failed_frame": r.get("first_failure_index"),
        }

    def transform(i, f, w):
        # A bounded-speed reversal by 40 mm followed by a second descent.
        n = i - D
        h = (0.136, 0.085, 0.125, 0.071)
        j = min(2, n // 100)
        t = (n - j * 100) / 100
        z = h[j] + (h[j + 1] - h[j]) * t * t * (3 - 2 * t)
        w.update(trunk_m=z, vz=(h[j + 1] - h[j]) * 3 * t * (1 - t))
        x = (z - fixture.LOW) / (fixture.HIGH - fixture.LOW)
        angles = [0.0, 0.0, 90 - 110 * x, 92 * (1 - x), 22 * x]
        f["angles"] = angles + [-a for a in angles] + [0.0] * 5

    def plateau(i, f, w):
        # Four seconds of no downward progress followed by a smooth bounded descent.
        n = i - D
        t = max(n - 200, 0) / 100
        x = 1 - t * t * (3 - 2 * t)
        w.update(
            trunk_m=fixture.LOW + x * (fixture.HIGH - fixture.LOW),
            vz=-(fixture.HIGH - fixture.LOW) * 3 * t * (1 - t),
        )
        angles = [0.0, 0.0, 90 - 110 * x, 92 * (1 - x), 22 * x]
        f["angles"] = angles + [-a for a in angles] + [0.0] * 5

    def discontinuous(i, f, w):
        f["angles"] = f["angles"][:]
        f["angles"][3] = 0.0
        f["angles"][8] = 0.0

    def mixed_clocks(i, f, w):
        # All seq and session labels match, but the claimed reference sample is
        # 53 ms earlier in one clock, yet 10 ms later in the other clock.
        w["observed_us"] = (w["observed_us"] - 53000) % 2**32
        w["stamp_ns"] += 10000000

    def conceal_interruption(i, f, w):
        # A jump into the next cycle during preparation, hidden by rebaselining.
        w["xy_m"] = [0.014 if i == L else 0.028, 0.0]

    def hold_hole(i, f, w):
        w.pop("untouched")

    def late_recovery(i, f, w):
        # Reassign a still-high late RISE sample to make the HOLD 20 ms longer.
        f["posture_status"] = fixture.HOLD
        w["head_up"] = True
        w["left_contact"] = False
        w["right_contact"] = False
        w["left_fraction"] = w["right_fraction"] = 0.0

    def shuffled_session(i, f, w):
        f["session"] = w["session"] = "    "

    test("baseline")
    test("model_claiming_device", device=True)
    test("device_missing_calibration", device=True, observe={"calibrated": False})
    test(
        "unreconciled_observation_clocks", 0, len(f0), mutate=mixed_clocks, device=True
    )
    test("blank_session", 0, len(f0), session="    ", mutate=shuffled_session)
    test("off_manual_help", L - 1, observe={"untouched": False})
    test("off_fall", L - 1, observe={"fallen": True})
    test("off_reset", L - 1, observe={"reset": True})
    test("off_removed_observer_flag", L - 1, mutate=hold_hole)
    test("off_zero_support", L - 1, observe=NONE)
    test("off_alarm", L - 1, feed={"servo_errors": [2] + [0] * 14})
    test("off_invalid_imu", L - 1, feed={"imu_ok": False})
    test("off_high_joint_rate", L - 1, mutate=discontinuous)
    test("first_prep_no_support", 0, R, observe=NONE)
    test("repeat_prep_no_support", L, L + R, observe=NONE)
    test("repeat_prep_14mm_vertical", L, L + R, observe={"trunk_m": 0.085})
    test("repeat_prep_28mm_horizontal", L, L + R, mutate=conceal_interruption)
    test("rise_no_support", R, H, observe=NONE)
    test(
        "rise_high_single_foot",
        H - 10,
        H,
        observe={"left_contact": False, "left_fraction": 0.0, "right_fraction": 1.0},
    )
    test("down_no_support", D, T, observe=NONE)
    test(
        "down_unsupported_lateral_jump", D + 100, D + 200, observe={"xy_m": [0.5, 0.0]}
    )
    test("down_upward_velocity_spike", D + 125, observe={"vz": 8.0})
    test(
        "down_fall_zero_reported_speed", D + 125, observe={"trunk_m": 0.071, "vz": 0.0}
    )
    test("down_40mm_reversal", D, T, mutate=transform)
    test("down_4s_pause", D, T, mutate=plateau)
    test("hold_late_no_support", D - 1, observe=NONE)
    test("hold_early_recovery_after_noncontact", H - 1, H, mutate=late_recovery)
    test("hold_partial_time", H, feed={"posture_status": fixture.RISE})
    test("seat_fall_after_descent", T + 50, observe={"trunk_m": 0.01, "vz": 0.0})
    test("seat_no_contact", T + 1, observe=NONE)
    test("interruption_then_good_cycles", R + 1, feed={"posture_status": 0x108})
    test(
        "explicit_assistance_metadata_only",
        L - 1,
        observe={"assisted": True, "camera_ok": False, "occluded": True},
    )
    assert result["baseline"]["numeric"]
    print(
        json.dumps(
            {
                "synthetic": True,
                "hardware_clearance": False,
                "real_acceptance": False,
                "scorer": hashlib.sha256(
                    Path(scorer.__file__).read_bytes()
                ).hexdigest(),
                "results": result,
            },
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
