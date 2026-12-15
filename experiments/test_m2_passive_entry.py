"""Synthetic, bus-order observations only. No controller or transport is required."""

import math
import unittest
from copy import deepcopy

from m2_passive_entry import audit, candidate12_coverage

AXES = (10, 11, 12, 13, 14, 20, 21, 22, 23, 24, 30, 31, 32, 33, 34)
TICK = 360 / 4095
MOD = 2**32


def samples(count=249, *, wrap=70, imu_lag=4000):
    # No float can distinguish consecutive ns at this host-clock origin.
    rows = []
    for i in range(count):
        sample = (i - wrap) * 10000
        rows.append(
            {
                "kind": "feedback",
                "seq": (i - wrap) % MOD,
                "epoch": 3,
                "sample_us": sample % MOD,
                "imu_us": (sample - imu_lag) % MOD,
                "ns": 10**18 + 537 + i * 10000000,
                "mask": 32767,
                "enabled": False,
                "watchdog": False,
                "imu_ok": True,
                "servo_errors": [0] * 15,
                "angles": [0.0] * 15,
                "fused_gravity": [0.0, 0.0, -1.0],
                "gyro_corrected": [0.0] * 3,
            }
        )
    return rows


def gravity(deg):
    a = math.radians(deg)
    return [math.sin(a), 0, -math.cos(a)]


class PassiveTimingTest(unittest.TestCase):
    def test_exact_intervals_and_unsigned_wrap_at_window_edges(self):
        for wrap in (1, 69, 70, 71, 247, 248):
            with self.subTest(wrap=wrap):
                rows = samples(wrap=wrap)
                result = audit(AXES, rows)
                self.assertEqual(result["reference_end_index"], 70)
                self.assertEqual(result["reference"]["samples"], 71)
                self.assertEqual(result["later"]["samples"], 178)
                self.assertEqual(result["whole_window"]["samples"], 249)
                self.assertEqual(result["followup_us"], 1780000)
                self.assertIs(result["stationary_only"], True)
                self.assertIsNone(result["independent_foot_load"])
                self.assertIsNone(result["transport_bound_us"])
                for key in (
                    "raw_acceleration_verified",
                    "hardware_clearance",
                    "real_acceptance",
                ):
                    self.assertIs(result[key], False)

    def test_never_round_a_short_reference_up(self):
        for key in ("sample_us", "imu_us", "ns"):
            with self.subTest(clock=key):
                rows = samples(250)
                for r in rows[70:]:
                    r[key] -= 1
                    if key != "ns":
                        r[key] %= MOD
                with self.assertRaises(ValueError):
                    audit(AXES, rows[:71])
                with self.assertRaises(ValueError):
                    audit(AXES, rows[:-1])
                outcome = audit(AXES, rows)
                self.assertEqual(outcome["reference_end_index"], 71)
                self.assertEqual(outcome["followup_us"], 1780000)

    def test_one_ns_short_across_non_integral_microsecond_cut(self):
        # Flooring each elapsed time independently would credit 1,780,000 us.
        for delta_ns in (-1, 0, 1):
            with self.subTest(delta_ns=delta_ns):
                rows = samples()
                rows[70]["ns"] += 999
                rows[-1]["ns"] += 999 + delta_ns
                if delta_ns < 0:
                    with self.assertRaisesRegex(ValueError, "short_followup"):
                        audit(AXES, rows)
                else:
                    self.assertEqual(audit(AXES, rows)["followup_us"], 1780000)

    def test_followup_span_required_on_each_device_clock(self):
        for key in ("sample_us", "imu_us"):
            with self.subTest(clock=key):
                rows = samples()
                rows[-1][key] = (rows[-1][key] - 1) % MOD
                with self.assertRaisesRegex(ValueError, "short_followup"):
                    audit(AXES, rows)

    def test_missing_and_broken_streams(self):
        for n in (0, 1, 70, 71, 248):
            with self.subTest(n=n), self.assertRaises(ValueError):
                audit(AXES, samples(n))
        for field, value in (
            ("epoch", 4),
            ("seq", 0),
            ("sample_us", 0),
            ("ns", 0),
            ("imu_us", -1),
            ("seq", MOD),
            ("sample_us", True),
            ("ns", 1.5),
            ("ns", float("nan")),
        ):
            rows = samples()
            rows[71][field] = value
            with self.subTest(field=field, value=value), self.assertRaises(ValueError):
                audit(AXES, rows)
        rows = samples(250)
        del rows[70]
        with self.assertRaisesRegex(ValueError, "stream_gap"):
            audit(AXES, rows)

    def test_exact_gap_limits_and_imu_age(self):
        self.assertTrue(audit(AXES, samples(imu_lag=74999))["stationary_only"])
        for lag in (75000, -1):
            with (
                self.subTest(lag=lag),
                self.assertRaisesRegex(ValueError, "clock_or_age"),
            ):
                audit(AXES, samples(imu_lag=lag))
        for field, extra in (("imu_us", 65000), ("sample_us", 65000), ("ns", 65000000)):
            rows = samples(imu_lag=66000 if field == "imu_us" else 4000)
            for r in rows[125:]:
                r[field] += extra
            with (
                self.subTest(field=field),
                self.assertRaisesRegex(ValueError, "stream_gap"),
            ):
                audit(AXES, rows)

    def test_one_reused_imu_is_not_a_second_orientation_observation(self):
        rows = samples()
        rows[19]["fused_gravity"] = gravity(0.6)
        rows[20]["imu_us"] = rows[19]["imu_us"]
        rows[20]["fused_gravity"] = gravity(0.6)
        report = audit(AXES, rows)
        self.assertEqual(report["reference"]["reused_imu"], 1)
        self.assertEqual(report["later"]["reused_imu"], 0)
        self.assertEqual(report["whole_window"]["reused_imu"], 1)
        a = math.radians(0.6)
        expected = math.degrees(math.atan2(math.sin(a), 69 + math.cos(a)))
        self.assertAlmostEqual(report["later"]["direction_deg"], expected, places=10)
        rows[21]["imu_us"] = rows[20]["imu_us"]
        with self.assertRaisesRegex(ValueError, "invalid_imu_reuse"):
            audit(AXES, rows)

    def test_reuse_cannot_set_the_cut_or_cover_a_short_followup(self):
        rows = samples(250)
        rows[70]["imu_us"] = rows[69]["imu_us"]
        report = audit(AXES, rows)
        self.assertEqual(report["reference_end_index"], 71)
        rows[-1]["imu_us"] = rows[-2]["imu_us"]
        with self.assertRaisesRegex(ValueError, "short_followup"):
            audit(AXES, rows)

    def test_duplicate_imu_payload_must_be_unchanged(self):
        for key in ("fused_gravity", "gyro_corrected"):
            rows = samples()
            rows[72]["imu_us"] = rows[71]["imu_us"]
            rows[72][key][0] = 0.01
            with (
                self.subTest(field=key),
                self.assertRaisesRegex(ValueError, "invalid_imu_reuse"),
            ):
                audit(AXES, rows)


class PassiveEvidenceTest(unittest.TestCase):
    def test_bus_order_and_strict_feedback_flags(self):
        for order in (AXES[::-1], AXES[:-1], (10.0, *AXES[1:])):
            with (
                self.subTest(order=order),
                self.assertRaisesRegex(ValueError, "motor_order"),
            ):
                audit(order, samples())
        for field, value in (
            ("kind", "other"),
            ("enabled", True),
            ("enabled", 0),
            ("imu_ok", False),
            ("imu_ok", 1),
            ("watchdog", True),
            ("mask", 32766),
            ("mask", 32767.0),
        ):
            for idx in (0, 70, 71, -1):
                rows = samples()
                rows[idx][field] = value
                with (
                    self.subTest(field=field, index=idx),
                    self.assertRaises(ValueError),
                ):
                    audit(AXES, rows)

    def test_alarm_on_any_axis_including_last_frame(self):
        for axis in range(15):
            rows = samples()
            rows[-1]["servo_errors"][axis] = 2
            with self.subTest(axis=axis), self.assertRaisesRegex(ValueError, "alarm"):
                audit(AXES, rows)

    def test_bad_or_incomplete_vectors(self):
        for key in ("angles", "gyro_corrected", "fused_gravity", "servo_errors"):
            for value in (math.nan, math.inf, -math.inf, True, None, "0", 10**400):
                rows = samples()
                rows[90][key][0] = value
                with self.subTest(key=key, value=value), self.assertRaises(ValueError):
                    audit(AXES, rows)
            rows = samples()
            rows[90][key].pop()
            with self.subTest(key=key), self.assertRaises(ValueError):
                audit(AXES, rows)

    def test_encoder_endpoints_and_out_of_range(self):
        for raw in (0, 4095, -1, 4096, -0.25, 4095.25):
            rows = samples()
            for r in rows:
                r["angles"][-1] = (2047 - raw) * TICK
            with self.subTest(raw=raw):
                if 0 <= raw <= 4095:
                    self.assertTrue(audit(AXES, rows)["stationary_only"])
                else:
                    with self.assertRaisesRegex(ValueError, "encoder"):
                        audit(AXES, rows)

    def test_freeze_before_distinct_stationary_plateau(self):
        for delta in (11, 12, -12):
            rows = samples()
            for row in rows[71:]:
                row["angles"][-1] = delta * TICK
            before = deepcopy(rows)
            result = audit(AXES, rows)
            with self.subTest(delta=delta):
                self.assertEqual(result["reference"]["delta_ticks"], 0)
                self.assertEqual(result["later"]["span_ticks"], 0)
                self.assertEqual(result["later"]["delta_ticks"], abs(delta))
                self.assertIs(result["stationary_only"], abs(delta) <= 11)
                self.assertEqual(before, rows)

    def test_global_span_cannot_be_hidden_by_local_bounds(self):
        rows = samples()
        rows[0]["angles"][0] = -6 * TICK
        rows[-1]["angles"][0] = 6 * TICK
        result = audit(AXES, rows)
        self.assertTrue(result["reference"]["within_bounds"])
        self.assertTrue(result["later"]["within_bounds"])
        self.assertEqual(result["whole_window"]["span_ticks"], 12)
        self.assertEqual(result["whole_window"]["delta_ticks"], 6)
        self.assertFalse(result["whole_window"]["within_bounds"])
        self.assertFalse(result["stationary_only"])

    def test_direction_cannot_be_refitted_from_later_samples(self):
        for drift in (0.749, 0.75, 0.751):
            rows = samples()
            for r in rows[71:]:
                r["fused_gravity"] = gravity(drift)
            result = audit(AXES, rows)
            with self.subTest(drift=drift):
                self.assertEqual(result["reference"]["direction_deg"], 0)
                self.assertAlmostEqual(result["later"]["direction_deg"], drift)
                self.assertIs(result["stationary_only"], drift <= 0.75)

    def test_motion_tilt_and_gravity_limits(self):
        for tilt, speed, ok in ((10.86, 2, True), (10.88, 0, False), (0, 2.001, False)):
            rows = samples()
            for r in rows:
                r["fused_gravity"] = gravity(tilt)
            rows[70]["gyro_corrected"] = [0, speed, 0]
            with self.subTest(tilt=tilt, speed=speed):
                self.assertIs(audit(AXES, rows)["stationary_only"], ok)
        for norm in (0.89, 1.11):
            rows = samples()
            rows[-1]["fused_gravity"] = [0, 0, -norm]
            with self.subTest(norm=norm), self.assertRaisesRegex(ValueError, "gravity"):
                audit(AXES, rows)


class Candidate12Coverage(unittest.TestCase):
    def test_exact_disjoint_coverage_on_wrap(self):
        for wrap in (70, 110, 230):
            result = candidate12_coverage(AXES, samples(372, wrap=wrap))
            self.assertEqual(result["reference_end_index"], 70)
            self.assertEqual(result["verification_start_index"], 71)
            self.assertEqual(result["verification_end_index"], 141)
            self.assertEqual(result["tail_us"], 2_300_000)
            self.assertTrue(result["timing_covered"])
            self.assertFalse(result["hardware_clearance"])
            self.assertFalse(result["real_acceptance"])
            self.assertFalse(result["preparation_executed"])

    def test_shorter_legacy_window(self):
        result = candidate12_coverage(AXES, samples())
        self.assertTrue(result["stationary_only"])
        self.assertFalse(result["timing_covered"])

    def test_no_rounding_up_on_any_clock(self):
        for field in ("sample_us", "imu_us", "ns"):
            rows = samples(372)
            rows[-1][field] -= 1
            result = candidate12_coverage(AXES, rows)
            self.assertEqual(result["tail_us"], 2_299_999)
            self.assertFalse(result["timing_covered"])

    def test_shared_endpoint_or_reused_imu_is_not_another_sample(self):
        for index in (71, 141):
            rows = samples(372)
            rows[index]["imu_us"] = rows[index - 1]["imu_us"]
            result = candidate12_coverage(AXES, rows)
            self.assertEqual(result["verification_end_index"], 142)
            self.assertFalse(result["timing_covered"])

    def test_late_motion_does_not_redefine_reference(self):
        rows = samples(372)
        rows[-1]["angles"][4] = 12 * TICK
        result = candidate12_coverage(AXES, rows)
        self.assertTrue(result["timing_covered"])
        self.assertTrue(result["reference"]["within_bounds"])
        self.assertFalse(result["stationary_only"])

    def test_reject_late_alarm(self):
        rows = samples(372)
        rows[-1]["servo_errors"][4] = 2
        with self.assertRaisesRegex(ValueError, "alarm"):
            candidate12_coverage(AXES, rows)


if __name__ == "__main__":
    unittest.main()
