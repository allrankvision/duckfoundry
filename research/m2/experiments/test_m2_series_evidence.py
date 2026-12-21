"""Adversarial five-cycle recordings generated in memory. No hardware or files."""

import unittest
from itertools import chain, pairwise

from m2_series_evidence import review

SESSION = "simulated"
SOURCE = "model"
U32 = 2**32
TICK_US = 20_000
LOW = 0.071
HIGH = 0.136
PREP, RISE, HOLD, DESCEND, SEAT, RESTORE, RELEASED, IDLE = (
    0x107,
    0x101,
    0x102,
    0x103,
    0x104,
    0x109,
    0x105,
    0x100,
)
# Include both end samples, so the HOLD interval is exactly 10 s and the
# descent exactly 6 s. The first-off to last-off interval is exactly 3 s.
PHASES = (
    (PREP, 3),
    (RISE, 301),
    (HOLD, 501),
    (DESCEND, 301),
    (SEAT, 151),
    (RESTORE, 3),
    (RELEASED, 2),
    (IDLE, 146),
)
LENGTH = sum(n for _, n in PHASES)


def start(phase, cycle=0):
    i = LENGTH * cycle
    for status, count in PHASES:
        if status == phase:
            return i
        i += count
    raise ValueError("Unknown phase")


def samples():
    for i in range(5 * LENGTH):
        local = i % LENGTH
        for phase, count in PHASES:
            if local < count:
                break
            local -= count
        t = local / (count - 1)
        # A smooth positional profile with zero velocity at either endpoint.
        blend = t * t * (3 - 2 * t)
        height = {RISE: blend, HOLD: 1.0, DESCEND: 1 - blend}.get(phase, 0.0)
        speed = {RISE: 1, DESCEND: -1}.get(phase, 0) * (HIGH - LOW) * t * (1 - t)
        knee = 92 * (1 - height)
        hip = 90 - 110 * height
        ankle = 22 * height
        stamp = i * TICK_US
        sample = (stamp - 25_000_000) % U32
        common = {
            "source": SOURCE,
            "session": SESSION,
            "epoch": 0,
            "seq": (i - 7) % U32,
        }
        feedback = {
            **common,
            "kind": "feedback",
            "ns": (stamp + TICK_US) * 1000,
            "transport_us": TICK_US,
            "sample_us": sample,
            "imu_us": sample,
            "posture_status": phase,
            "enabled": RISE <= phase <= SEAT,
            "servo_errors": [0] * 15,
            "watchdog": False,
            "mask": 32767,
            "imu_ok": True,
            "fused_gravity": [0.0, 0.0, -1.0],
            "gyro_corrected": [0.0] * 3,
            "angles": [0.0, 0.0, hip, knee, ankle, 0.0, 0.0, -hip, -knee, -ankle]
            + [0.0] * 5,
        }
        witness = {
            **common,
            "observed_us": sample,
            "stamp_ns": stamp * 1000,
            "left_fraction": 0.49,
            "right_fraction": 0.51,
            "left_contact": True,
            "right_contact": True,
            "foot_only": True,
            "no_external_support": True,
            "unperturbed": True,
            "untouched": True,
            "fallen": False,
            "reset": False,
            "trunk_m": LOW + height * (HIGH - LOW),
            "xy_m": [0.0, 0.0],
            "vz": speed,
            "head_up": phase == HOLD,
        }
        yield feedback, witness


def replace(rows, index, **changes):
    return chain(rows[:index], [{**rows[index], **changes}], rows[index + 1 :])


def device_witness(w, i, *, origin_ns=0, tick_ns=TICK_US * 1000):
    """Synthetic independent 30 Hz video, pose and faster foot-load streams."""
    frame = (i * tick_ns * 30) // 1_000_000_000
    return {
        **w,
        "source": "independent",
        "calibrated": True,
        "camera_ok": True,
        "occluded": False,
        "assisted": False,
        "manual_repositioned": False,
        "video_frame": frame,
        "video_start_ns": origin_ns + (frame * 1_000_000_000 + 29) // 30,
        "video_end_ns": origin_ns + ((frame + 1) * 1_000_000_000 + 29) // 30,
        "pose_seq": (i - 11) % U32,
        "pose_calibration_id": "test-pose",
        "load_source": "calibrated_feet",
        "load_calibration_id": "test-load",
        "load_seq": (2 * i - 5) % U32,
        "load_observed_us": w["observed_us"],
        "load_stamp_ns": w["stamp_ns"] + origin_ns,
        "stamp_ns": w["stamp_ns"] + origin_ns,
    }


class SeriesEvidenceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.feedback, cls.witness = zip(*samples(), strict=True)

    def evaluate(self, feedback=None, witness=None):
        result = review(
            iter(self.feedback if feedback is None else feedback),
            iter(self.witness if witness is None else witness),
            source=SOURCE,
            session=SESSION,
        )
        self.assertIs(result["real_acceptance"], False)
        self.assertIs(result["hardware_clearance"], False)
        return result

    def reject(self, feedback=None, witness=None):
        result = self.evaluate(feedback, witness)
        self.assertIs(result["meets_numeric_criteria"], False)
        self.assertTrue(result["blockers"])

    def test_five_continuous_cycles_with_independent_u32_wraps(self):
        result = self.evaluate()
        self.assertEqual(result["blockers"], [])
        self.assertIs(result["meets_numeric_criteria"], True)
        self.assertEqual(len(result["cycles"]), 5)
        for cycle in result["cycles"]:
            self.assertEqual(cycle["stand_us"], 10_000_000)
            self.assertEqual(cycle["seat_us"], 3_000_000)
            self.assertEqual(cycle["off_us"], 3_000_000)

    def test_feedback_kind_and_aliased_observation_are_rejected_explicitly(self):
        for kind in ("command", None):
            rows = list(self.feedback)
            rows[0] = rows[0].copy()
            if kind is None:
                del rows[0]["kind"]
            else:
                rows[0]["kind"] = kind
            self.assertEqual(self.evaluate(rows)["blockers"], ["feedback_kind"])
        merged = {**self.feedback[0], **self.witness[0]}
        for witness in (merged, merged.copy()):
            result = self.evaluate(
                chain([merged], self.feedback[1:]), chain([witness], self.witness[1:])
            )
            self.assertEqual(result["blockers"], ["observer_is_feedback"])

    def test_completed_dwell_followed_by_bad_last_sample_cannot_be_reused(self):
        # The preceding phase ends at the same height. Include that endpoint
        # to give one sample of margin beyond the full required interval.
        for phase, next_phase, reason in (
            (HOLD, DESCEND, "short_stand"),
            (SEAT, RESTORE, "short_seat"),
        ):
            i, last = start(phase) - 1, start(next_phase) - 1
            rows, witness = list(self.feedback), list(self.witness)
            rows[i] = {**rows[i], "posture_status": phase}
            witness[i] = {**witness[i], "head_up": phase == HOLD}
            self.assertTrue(self.evaluate(rows, witness)["meets_numeric_criteria"])
            witness[last] = {
                **witness[last],
                "left_contact": False,
                "left_fraction": 0.0,
            }
            self.assertEqual(self.evaluate(rows, witness)["blockers"], [reason])

    def test_off_tail_must_remain_quiet_and_continuous_through_the_final_frame(self):
        for i in (start(RESTORE), start(IDLE), LENGTH - 1, len(self.feedback) - 1):
            result = self.evaluate(replace(self.feedback, i, gyro_corrected=[0, 90, 0]))
            self.assertEqual(result["blockers"], ["off_motion"])
            result = self.evaluate(
                witness=replace(self.witness, i, trunk_m=LOW + 0.01, vz=0.0)
            )
            self.assertEqual(result["blockers"], ["off_motion"])
        # Each clock is still aligned with its pair. Both host times jump to
        # an exact 75 ms interval on the final observation.
        i = len(self.feedback) - 1
        jump_ns = 55_000_000
        result = self.evaluate(
            replace(self.feedback, i, ns=self.feedback[i]["ns"] + jump_ns),
            replace(self.witness, i, stamp_ns=self.witness[i]["stamp_ns"] + jump_ns),
        )
        self.assertEqual(result["blockers"], ["clock_gap"])

    def test_rise_must_reach_stand_height_before_the_hold(self):
        result = self.evaluate(
            witness=(
                dict(w, trunk_m=min(w["trunk_m"], 0.124)) if i < start(HOLD) else w
                for i, w in enumerate(self.witness)
            )
        )
        self.assertEqual(result["blockers"], ["rise_end_height"])

    def test_preparation_needs_two_unperturbed_samples(self):
        self.reject(self.feedback[2:], self.witness[2:])
        self.reject(witness=replace(self.witness, 1, unperturbed=False))

    def test_repositioning_at_start_of_next_preparation(self):
        self.reject(
            witness=(
                {**w, "xy_m": [0.5, 0.0]} if i >= LENGTH else w
                for i, w in enumerate(self.witness)
            )
        )

    def test_horizontal_jump_cannot_be_hidden_at_the_power_edge(self):
        for index in (start(HOLD) + 50, start(SEAT) + 70, start(RESTORE)):
            with self.subTest(index=index):
                result = self.evaluate(
                    witness=(
                        {**w, "xy_m": [0.5, 0.0]} if i >= index else w
                        for i, w in enumerate(self.witness)
                    )
                )
                self.assertEqual(result["blockers"], ["horizontal_jump"])

    def test_gradual_horizontal_drift_during_stance_is_not_a_stable_hold(self):
        first = start(HOLD)
        result = self.evaluate(
            witness=(
                {**w, "xy_m": [max(0, i - first) * 0.0001, 0.0]}
                for i, w in enumerate(self.witness)
            )
        )
        self.assertEqual(result["blockers"], ["short_stand"])

    def test_jaw_only_motion_cannot_demonstrate_leg_extension(self):
        frozen = self.feedback[0]["angles"][:-1]
        self.reject({**f, "angles": [*frozen, f["angles"][2]]} for f in self.feedback)

    def test_shifted_model_witness_clock_with_correct_sequence(self):
        for offset in (1, 2_000_000_000):
            with self.subTest(offset=offset):
                self.reject(
                    witness=(
                        {**w, "stamp_ns": w["stamp_ns"] + offset} for w in self.witness
                    )
                )

    def test_final_reused_sample_does_not_complete_a_dwell(self):
        for i in (
            start(DESCEND) - 1,
            start(RESTORE) - 1,
            LENGTH - 1,
            len(self.feedback) - 1,
        ):
            with self.subTest(index=i):
                self.reject(
                    replace(self.feedback, i, imu_us=self.feedback[i - 1]["imu_us"])
                )

    def test_mid_window_reuse_restarts_each_clock(self):
        for phase, offset, key, why in [
            (HOLD, 250, "stand_us", "short_stand"),
            (SEAT, 75, "seat_us", "short_seat"),
            (RESTORE, 75, "off_us", "early_repeat"),
        ]:
            i = start(phase) + offset
            r = self.evaluate(replace(self.feedback, i, imu_us=self.feedback[i - 1]["imu_us"]))
            self.assertEqual(r["blockers"], [why])
            cycle = r["cycles"][0]
            self.assertEqual(cycle[key], (offset - 1) * TICK_US)
            self.assertEqual(cycle["imu_interruptions"], {
                key: {"count": 1, "last_seq": self.feedback[i]["seq"]}
            })

    def test_extra_tail_cannot_keep_earlier_off_credit(self):
        f, w = list(self.feedback), list(self.witness)
        for j in range(2):
            f.append(dict(f[-1], seq=f[-1]["seq"] + 1, ns=f[-1]["ns"] + TICK_US * 1000,
                          sample_us=f[-1]["sample_us"] + TICK_US,
                          imu_us=f[-1]["imu_us"] + j * 2 * TICK_US))
            w.append(dict(w[-1], seq=f[-1]["seq"], stamp_ns=w[-1]["stamp_ns"] + TICK_US * 1000,
                          observed_us=w[-1]["observed_us"] + TICK_US))
        r = self.evaluate(f, w)
        self.assertEqual(r["blockers"], ["incomplete_release"])
        self.assertEqual(r["cycles"][-1]["off_us"], 0)

    def test_explicit_device_claims_still_require_an_independent_timed_witness(self):
        # Synthetic rows with device-like metadata exercise validation only.
        def score(source="independent", calibrated=True, supervised=False, offset=0):
            feedback = (
                {**f, "source": "device", "supervised": supervised, "autonomous": True}
                for f in self.feedback
            )
            witness = (
                {
                    **device_witness(w, i),
                    "source": source,
                    "calibrated": calibrated,
                    "stamp_ns": w["stamp_ns"] + offset,
                }
                for i, w in enumerate(self.witness)
            )
            r = review(feedback, witness, source="device", session=SESSION)
            self.assertFalse(r["hardware_clearance"])
            self.assertFalse(r["real_acceptance"])
            self.assertFalse(r["source_authenticated"])
            return r

        for changes in (
            {"source": "model"},
            {"supervised": True},
            {"calibrated": False},
            {"offset": 75_000_000},
        ):
            with self.subTest(changes=changes):
                result = score(**changes)
                self.assertFalse(result["meets_numeric_criteria"])
                self.assertTrue(result["blockers"])
        # Metadata alone never upgrades a measurement to real acceptance.
        self.assertTrue(score()["meets_numeric_criteria"])

    def test_no_cherry_picking_partial_or_repeated_runs(self):
        self.reject(self.feedback[:-LENGTH], self.witness[:-LENGTH])
        self.reject(self.feedback[:-1], self.witness[:-1])
        self.reject(self.feedback[:LENGTH] * 5, self.witness[:LENGTH] * 5)
        self.reject(self.feedback[LENGTH:], self.witness[LENGTH:])

    def test_an_alarm_at_any_power_state_vetoes_the_series(self):
        for phase in (PREP, RISE, HOLD, DESCEND, SEAT, RESTORE, RELEASED, IDLE):
            with self.subTest(phase=phase):
                self.reject(
                    replace(self.feedback, start(phase), servo_errors=[0] * 14 + [2])
                )
        self.reject(
            replace(self.feedback, len(self.feedback) - 1, servo_errors=[2] + [0] * 14)
        )

    def test_missing_duplicate_and_extra_rows(self):
        i = start(DESCEND)
        for loss in (-1, 1):
            with self.subTest(change=loss):
                f = self.feedback[:i] + self.feedback[i + loss :]
                w = self.witness[:i] + self.witness[i + loss :]
                self.reject(f, w)
                self.reject(f)
                self.reject(witness=w)
        self.reject(witness=self.witness[:-1])
        self.reject(witness=self.witness + self.witness[-1:])
        self.reject(self.feedback + self.feedback[-1:])
        self.reject(witness=())

    def test_wrong_session_epoch_or_source_even_on_both_streams(self):
        i = start(PREP, 1)
        for change in (
            {"source": "hardware"},
            {"session": "other"},
            {"epoch": 1},
            {"seq": self.feedback[i]["seq"] + 1},
        ):
            with self.subTest(change=change):
                self.reject(
                    replace(self.feedback, i, **change),
                    replace(self.witness, i, **change),
                )
                self.reject(witness=replace(self.witness, i, **change))

    def test_contiguous_reindexed_tail_cannot_hide_intercycle_drop_or_reset(self):
        for change in ("skip", "reset"):

            def shifted(rows, change=change):
                for i, x in enumerate(rows):
                    if i >= LENGTH:
                        seq = (x["seq"] + 1) % U32 if change == "skip" else i - LENGTH
                        yield {**x, "seq": seq}
                    else:
                        yield x

            with self.subTest(change=change):
                self.reject(shifted(self.feedback), shifted(self.witness))

    def test_clock_gaps_stale_and_conflicting_samples(self):
        i = start(HOLD) + 5
        f, w = self.feedback[i], self.witness[i]
        for change in (
            {"ns": f["ns"] + 75_000_000},
            {"transport_us": 75000},
            {"sample_us": (f["sample_us"] + 75_000) % U32},
            {"imu_us": (f["sample_us"] - 75_000) % U32},
            {"imu_us": self.feedback[i - 1]["imu_us"], "gyro_corrected": [0.1, 0, 0]},
        ):
            with self.subTest(change=change):
                self.reject(replace(self.feedback, i, **change))
        for change in (
            {"stamp_ns": w["stamp_ns"] - TICK_US * 1000},
            {"observed_us": (w["observed_us"] + 75_000) % U32},
        ):
            with self.subTest(change=change):
                self.reject(witness=replace(self.witness, i, **change))

    def test_invalid_feedback_and_impossible_phase_order(self):
        for change in (
            {"servo_errors": None},
            {"watchdog": True},
            {"mask": 32766},
            {"imu_ok": False},
            {"enabled": False},
            {"posture_status": DESCEND},
            {"posture_status": 0x108},
            {"fused_gravity": [0, 0, 1]},
        ):
            with self.subTest(change=change):
                self.reject(replace(self.feedback, start(RISE) + 1, **change))
        self.reject(replace(self.feedback, start(RESTORE), enabled=True))
        self.reject(replace(self.feedback, start(HOLD, 1), posture_status=RISE))
        self.reject(replace(self.feedback, start(SEAT, 1), posture_status=DESCEND))

    def test_assistance_fall_touch_reset_including_between_cycles(self):
        for change in (
            {"untouched": False},
            {"unperturbed": False},
            {"fallen": True},
            {"no_external_support": False},
            {"reset": True},
        ):
            with self.subTest(change=change):
                self.reject(witness=replace(self.witness, LENGTH - 1, **change))

    def test_single_foot_head_support_or_nonphysical_measurements(self):
        for change in (
            {"left_fraction": 0.0, "right_fraction": 1.0, "left_contact": False},
            {"right_contact": False},
            {"foot_only": False},
            {"head_up": False},
            {"left_fraction": float("nan")},
            {"trunk_m": float("inf")},
            {"left_fraction": 0.05, "right_fraction": 0.01},
            {"no_external_support": 1},
        ):
            with self.subTest(change=change):
                self.reject(witness=replace(self.witness, start(HOLD) + 10, **change))

    def test_false_independence_and_missing_fields(self):
        self.reject(witness=self.feedback)
        for field in ("untouched", "no_external_support", "stamp_ns", "left_fraction"):
            with self.subTest(field=field):
                i = start(HOLD)
                stripped = {k: v for k, v in self.witness[i].items() if k != field}
                self.reject(
                    witness=chain(self.witness[:i], [stripped], self.witness[i + 1 :])
                )

    def test_fast_drop_detected_even_if_speed_is_reported_zero(self):
        i = start(DESCEND) + 150
        self.reject(witness=replace(self.witness, i, vz=-1.0))
        self.reject(witness=replace(self.witness, i, trunk_m=LOW, vz=0.0))

    def test_height_change_without_joint_motion_is_not_an_autonomous_stand(self):
        fixed = self.feedback[0]["angles"]
        self.reject({**f, "angles": fixed} for f in self.feedback)

    def test_free_model_requires_explicit_evidence_through_final_idle(self):
        free = [{**w, "free_dynamics": True} for w in self.witness]
        complete = self.evaluate(witness=free)
        self.assertTrue(complete["free_model_candidate"])
        self.assertFalse(complete["source_authenticated"])
        for i, marker in ((0, False), (start(HOLD, 2), 1), (-1, None)):
            with self.subTest(frame=i):
                changed = free.copy()
                changed[i] = {**self.witness[i], "free_dynamics": marker}
                if marker is None:
                    del changed[i]["free_dynamics"]
                result = self.evaluate(witness=changed)
                self.assertTrue(result["meets_numeric_criteria"])
                self.assertFalse(result["free_model_candidate"])
        failed = self.evaluate(witness=replace(free, len(free) - 1, fallen=True))
        self.assertFalse(failed["free_model_candidate"])
        self.assertFalse(self.evaluate()["free_model_candidate"])

    def test_device_clock_domains_must_agree_with_bound(self):
        # Shift both host time origins so a lagging observation has a positive
        # time even in the first frame. The observation precedes sampling by
        # 5 ms, in addition to the original sample-to-receipt delay.
        def check(skew_ns):
            feedback = (
                {
                    **f,
                    "source": "device",
                    "supervised": False,
                    "autonomous": True,
                    "ns": f["ns"] + 100_000_000,
                }
                for f in self.feedback
            )
            observations = (
                {
                    **device_witness(w, i, origin_ns=100_000_000),
                    "free_dynamics": True,
                    "stamp_ns": w["stamp_ns"] + 95_000_000 + skew_ns,
                    "observed_us": (w["observed_us"] - 5_000) % U32,
                }
                for i, w in enumerate(self.witness)
            )
            result = review(feedback, observations, source="device", session=SESSION)
            for k in (
                "source_authenticated",
                "free_model_candidate",
                "hardware_clearance",
                "real_acceptance",
            ):
                self.assertFalse(result[k])
            return result

        self.assertTrue(check(0)["meets_numeric_criteria"])
        self.assertTrue(check(9_999_999)["meets_numeric_criteria"])
        for skew in (-10_000_000, 10_000_000):
            self.assertEqual(check(skew)["blockers"], ["clock_disagreement"])

    def test_whitespace_session_does_not_identify_a_capture(self):
        session = "  \t"
        result = review(
            ({**f, "session": session} for f in self.feedback),
            ({**w, "session": session} for w in self.witness),
            session=session,
            source=SOURCE,
        )
        self.assertEqual(result["blockers"], ["identity"])

    def test_visibility_and_assistance_are_explicit_vetoes(self):
        for key, value in (
            ("camera_ok", False),
            ("camera_ok", 1),
            ("occluded", True),
            ("occluded", None),
            ("assisted", True),
            ("assisted", 0),
        ):
            with self.subTest(key=key, value=value):
                w = replace(self.witness, start(IDLE), **{key: value})
                self.assertEqual(
                    self.evaluate(witness=w)["blockers"], ["intervention_or_fall"]
                )

    def test_positive_load_without_corresponding_contact_is_invalid(self):
        for key in ("left_contact", "right_contact"):
            with self.subTest(key=key):
                w = replace(self.witness, 0, **{key: False})
                self.assertEqual(
                    self.evaluate(witness=w)["blockers"], ["contact_disagreement"]
                )

    def test_repeat_preparation_retains_previous_support_and_steady_requirements(self):
        for change in (
            {"left_fraction": 0.0, "left_contact": False, "right_fraction": 1.0},
            {"trunk_m": LOW + 0.014},
            {"vz": -0.051},
        ):
            with self.subTest(change=change):
                result = self.evaluate(witness=replace(self.witness, LENGTH, **change))
                self.assertEqual(result["blockers"], ["repeat_preparation"])
        result = self.evaluate(
            feedback=replace(self.feedback, LENGTH + 1, gyro_corrected=[0, 90, 0])
        )
        self.assertEqual(result["blockers"], ["repeat_preparation"])

    def test_preparation_keeps_original_reference_through_second_step(self):
        # Each step is legal by itself, but the cumulative displacement exceeds
        # the allowable radius from the preceding unpowered seat.
        obs = list(self.witness)
        for i, x in enumerate((0.014, 0.028, 0.028), start=LENGTH):
            obs[i] = {**obs[i], "xy_m": [x, 0.0]}
        result = self.evaluate(witness=obs)
        self.assertEqual(result["blockers"], ["repeat_preparation"])
        self.assertEqual(result["first_failure_index"], LENGTH + 1)

    def test_unpowered_encoder_steps_at_phase_boundaries(self):
        for i in (start(RESTORE), start(RELEASED), start(IDLE), LENGTH):
            with self.subTest(frame=i):
                angles = self.feedback[i]["angles"].copy()
                angles[3] -= 6.01
                result = self.evaluate(
                    feedback=replace(self.feedback, i, angles=angles)
                )
                self.assertEqual(result["blockers"], ["unpowered_joint_jump"])

    def test_powered_phases_cannot_hide_horizontal_jumps(self):
        for i in (start(RISE) + 2, start(DESCEND) + 100):
            with self.subTest(frame=i):
                result = self.evaluate(
                    witness=replace(self.witness, i, xy_m=[0.5, 0.0])
                )
                self.assertEqual(result["blockers"], ["horizontal_jump"])

    def test_first_low_rise_can_transfer_once_but_cannot_lose_support_afterward(self):
        single = {"left_contact": False, "left_fraction": 0.0, "right_fraction": 1.0}
        result = self.evaluate(witness=replace(self.witness, start(RISE), **single))
        self.assertTrue(result["meets_numeric_criteria"])
        for i in (start(RISE, 1), start(HOLD) - 1):
            with self.subTest(frame=i):
                result = self.evaluate(witness=replace(self.witness, i, **single))
                self.assertEqual(result["blockers"], ["rise_support"])
        # Once above seated height, a later return to that zone does not
        # entitle the same cycle to a second unsupported transfer.
        crossed = next(i for i, w in enumerate(self.witness) if w["trunk_m"] > 0.0859)
        w = replace(self.witness, crossed + 1, trunk_m=0.0858, **single)
        self.assertEqual(self.evaluate(witness=w)["blockers"], ["rise_support"])

    def test_descent_requires_bilateral_load_through_seat_entry(self):
        for i in (start(DESCEND), start(DESCEND) + 100, start(SEAT)):
            for change in (
                {"left_fraction": 0.0, "left_contact": False, "right_fraction": 1.0},
                {"left_fraction": 0.45, "right_fraction": 0.449},
            ):
                with self.subTest(frame=i, change=change):
                    result = self.evaluate(witness=replace(self.witness, i, **change))
                    self.assertEqual(result["blockers"], ["descent_support"])

    def test_fast_ascent_during_descent_is_also_invalid(self):
        i = start(DESCEND) + 150
        for change in (
            {"vz": 8.0},
            {"trunk_m": self.witness[i]["trunk_m"] + 0.005, "vz": 0.0},
        ):
            with self.subTest(change=change):
                result = self.evaluate(witness=replace(self.witness, i, **change))
                self.assertEqual(result["blockers"], ["rapid_descent"])

    def test_slow_descent_reversal_and_undershoot(self):
        for heights in ((HIGH, 0.085, 0.125, LOW), (HIGH, 0.080, 0.054, LOW)):
            with self.subTest(heights=heights):
                observations = list(self.witness)
                for j, (a, b) in enumerate(pairwise(heights)):
                    for n in range(100):
                        i = start(DESCEND) + 100 * j + n
                        t = n / 100
                        z = a + (b - a) * t * t * (3 - 2 * t)
                        speed = (b - a) * 3 * t * (1 - t)
                        observations[i] = {**observations[i], "trunk_m": z, "vz": speed}
                result = self.evaluate(witness=observations)
                self.assertLess(result["cycles"][0]["peak_descent_m_s"], 0.05)
                self.assertEqual(result["blockers"], ["descent_reversal"])

    def test_mid_descent_interval_separates_initial_wait_from_moving_time(self):
        # Four seconds of waiting followed by the nominal path at triple
        # speed. Both the normal and compressed profiles meet the speed cap.
        observations = list(self.witness)
        feedback = list(self.feedback)
        begin = start(DESCEND)
        for offset in range(301):
            i = begin + offset
            j = begin + max(0, offset - 200) * 3
            src = self.witness[j]
            observations[i] = {
                **observations[i],
                "trunk_m": src["trunk_m"],
                "vz": src["vz"] * 3,
            }
            feedback[i] = {**feedback[i], "angles": self.feedback[j]["angles"]}
        result = self.evaluate(feedback, observations)
        self.assertTrue(result["meets_numeric_criteria"])
        paused, normal = result["cycles"][:2]
        self.assertEqual(paused["descent_us"], normal["descent_us"])
        self.assertEqual(normal["middle_descent_us"], 2_700_000)
        self.assertEqual(paused["middle_descent_us"], 900_000)

    def test_discontinuous_first_powered_sample_cannot_start_a_new_pose(self):
        for i in (
            start(RISE),
            start(RISE, 1),
            start(RISE) + 60,
            start(HOLD) + 35,
            start(SEAT) + 40,
        ):
            with self.subTest(i=i):
                w = replace(self.witness, i, trunk_m=self.witness[i]["trunk_m"] + 0.02)
                self.assertEqual(
                    self.evaluate(witness=w)["blockers"], ["vertical_jump"]
                )
                angles = self.feedback[i]["angles"].copy()
                angles[3] += 50
                self.assertEqual(
                    self.evaluate(feedback=replace(self.feedback, i, angles=angles))[
                        "blockers"
                    ],
                    ["powered_joint_jump"],
                )


class DeviceWitnessTests(unittest.TestCase):
    """Numerical checks only. Every acquisition in this fixture is synthetic."""

    @classmethod
    def setUpClass(cls):
        cls.feedback = []
        cls.witness = []
        for i, (f, w) in enumerate(samples()):
            cls.feedback.append(
                {**f, "source": "device", "autonomous": True, "supervised": False}
            )
            cls.witness.append(device_witness(w, i))

    def score(self, witness, feedback=None):
        r = review(
            self.feedback if feedback is None else feedback,
            witness,
            source="device",
            session=SESSION,
        )
        self.assertFalse(r["real_acceptance"])
        self.assertFalse(r["hardware_clearance"])
        self.assertFalse(r["source_authenticated"])
        return r

    def reject(self, i, row, blocker):
        r = self.score(chain(self.witness[:i], (row,), self.witness[i + 1 :]))
        self.assertEqual(r["blockers"], [blocker])
        self.assertEqual(r["first_failure_index"], i)
        self.assertFalse(r["meets_numeric_criteria"])

    def test_require_explicit_camera_and_intervention_status(self):
        for k in ("camera_ok", "occluded", "assisted", "manual_repositioned"):
            for missing in (True, False):
                row = self.witness[1].copy()
                if missing:
                    del row[k]
                else:
                    row[k] = int(row[k])
                with self.subTest(field=k, missing=missing):
                    self.reject(
                        1,
                        row,
                        "unverified_observation"
                        if missing or k == "manual_repositioned"
                        else "intervention_or_fall",
                    )
        self.reject(
            LENGTH,
            {**self.witness[LENGTH], "manual_repositioned": True},
            "unverified_observation",
        )
        for key in ("manual_repositioned", "assisted", "occluded", "camera_ok"):
            f = replace(self.feedback, 0, **{key: key != "camera_ok"})
            self.assertEqual(
                self.score(self.witness, f)["blockers"], ["unverified_observation"]
            )

    def test_distinct_acquisitions_and_fixed_calibration(self):
        for k in ("load_seq", "pose_seq", "load_stamp_ns", "load_observed_us"):
            with self.subTest(field=k):
                row = self.witness[1].copy()
                del row[k]
                self.reject(1, row, "measurement_clock")
                self.reject(1, {**row, k: False}, "measurement_clock")
        for k in ("pose_seq", "load_seq"):
            for change in (0, -1):
                self.reject(
                    1,
                    {**self.witness[1], k: self.witness[0][k] + change},
                    "measurement_reuse_or_gap",
                )
        self.reject(
            1,
            {
                **self.witness[1],
                "load_stamp_ns": 0,
                "load_observed_us": self.witness[0]["load_observed_us"],
            },
            "measurement_reuse_or_gap",
        )
        for key in ("load_calibration_id", "pose_calibration_id"):
            self.reject(1, {**self.witness[1], key: " "}, "measurement_source")
            self.reject(1, {**self.witness[1], key: "other"}, "calibration_changed")
        self.reject(
            0,
            {**self.witness[0], "load_source": "projected_geometry"},
            "measurement_source",
        )

    def test_30_hz_video_can_cover_100_hz_feedback_without_retiming(self):
        # Twice as many source samples, with new sensor timestamps and
        # counters. One native video interval spans three or four samples.
        fs, ws = [], []
        for i, (f, w) in enumerate(samples()):
            for part in (0, 1):
                j = 2 * i + part
                ns = j * 10_000_000
                us = (f["sample_us"] + part * 10_000) % U32
                fs.append(
                    {
                        **f,
                        "source": "device",
                        "seq": j,
                        "ns": ns + 20_000_000,
                        "sample_us": us,
                        "imu_us": us,
                        "autonomous": True,
                        "supervised": False,
                    }
                )
                obs = {**w, "seq": j, "stamp_ns": ns, "observed_us": us}
                ws.append(device_witness(obs, j, tick_ns=10_000_000))
        self.assertEqual(ws[0]["video_frame"], ws[3]["video_frame"])
        self.assertNotEqual(ws[0]["video_frame"], ws[4]["video_frame"])
        self.assertTrue(self.score(ws, fs)["meets_numeric_criteria"])
        for key in ("pose_seq", "load_seq"):
            bad = replace(ws, 1, **{key: ws[0][key]})
            self.assertEqual(
                self.score(bad, fs)["blockers"], ["measurement_reuse_or_gap"]
            )

    def test_retimed_or_missing_video_interval_is_not_coverage(self):
        self.reject(
            1, {**self.witness[1], "video_end_ns": 20_000_000}, "video_coverage"
        )
        self.reject(1, {**self.witness[1], "video_frame": False}, "video_coverage")
        self.reject(
            1, {**self.witness[1], "video_end_ns": 75_000_000}, "video_coverage"
        )
        self.reject(
            1, {**self.witness[1], "video_end_ns": 30_000_000}, "video_discontinuity"
        )
        self.reject(2, {**self.witness[2], "video_frame": 0}, "video_discontinuity")
        self.reject(
            2, {**self.witness[2], "video_start_ns": 39_000_000}, "video_discontinuity"
        )

    def test_force_age_and_force_clock_also_bound_dwell(self):
        i = 3
        row = self.witness[i]
        self.reject(
            i,
            {**row, "load_observed_us": (row["observed_us"] + 1) % U32},
            "load_alignment",
        )
        self.reject(
            i, {**row, "load_stamp_ns": row["stamp_ns"] - 10_000_000}, "load_alignment"
        )
        self.reject(
            i,
            {
                **row,
                "load_stamp_ns": row["stamp_ns"] - 55_000_000,
                "load_observed_us": (row["observed_us"] - 55_000) % U32,
            },
            "load_alignment",
        )
        for index, reason in (
            (start(DESCEND) - 1, "short_stand"),
            (len(self.witness) - 1, "incomplete_release"),
        ):
            row = self.witness[index]
            r = self.score(
                replace(
                    self.witness,
                    index,
                    load_stamp_ns=row["stamp_ns"] - 1000,
                    load_observed_us=(row["observed_us"] - 1) % U32,
                )
            )
            self.assertEqual(r["blockers"], [reason])
