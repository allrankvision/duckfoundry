import unittest

from m2_alignment_timing import MASK, AlignmentTiming


def row(i):
    t = (MASK - 85000 + i * 10000) & MASK
    return {
        "kind": "feedback",
        "epoch": 4,
        "seq": (MASK - 8 + i) & MASK,
        "ns": i * 10_000_000,
        "sample_us": t,
        "imu_us": (t - 1000) & MASK,
        "angles": [0.0] * 15,
        "mask": 32767,
        "imu_ok": True,
        "enabled": False,
        "watchdog": False,
        "servo_errors": [0] * 15,
        "posture_status": 256,
        "fused_gravity": [0.0, 0.0, -1.0],
        "gyro_corrected": [0.0] * 3,
    }


class Timing(unittest.TestCase):
    def start(self, n=20):
        self.clock = AlignmentTiming(phase=256, enabled=False)
        for i in range(n):
            self.add(row(i))

    def add(self, r):
        result = self.clock.observe(r, screened=True)
        self.assertIsNone(result["load"])
        self.assertIsNone(result["transport_bound_us"])
        self.assertFalse(result["real_acceptance"] or result["hardware_clearance"])
        return result

    def test_three_wrapping_counters_and_jitter(self):
        self.start()
        self.assertTrue(self.add(row(20))["timing_only"])
        for key in ["imu_us", "sample_us", "ns"]:
            self.start()
            r = row(20)
            r[key] -= 1
            self.assertEqual(self.add(r)["reason"], "short")
            self.assertTrue(self.add(row(21))["timing_only"])

    def test_no_credit_for_repeat_even_if_previous_duration_sufficient(self):
        self.start(21)
        r = row(21)
        r["imu_us"] = row(20)["imu_us"]
        self.assertEqual(self.add(r)["reason"], "repeated")
        self.assertTrue(self.add(row(22))["timing_only"])

    def test_mutated_or_persistent_repeat(self):
        for key in ["fused_gravity", "gyro_corrected", None]:
            self.start()
            r = row(20)
            r["imu_us"] = row(19)["imu_us"]
            if key:
                r[key][0] = 0.001
            else:
                self.add(r)
                r = row(21)
                r["imu_us"] = row(19)["imu_us"]
            self.assertEqual(self.add(r)["reason"], "imu")
            self.assertFalse(self.add(row(22))["timing_only"])

    def test_each_gap_or_unhealthy_sample_invalidates_window(self):
        base = row(20)
        for key, value in {
            "epoch": 0,
            "seq": 0,
            "ns": 215000000,
            "imu_us": base["sample_us"] + 1,
            "sample_us": base["sample_us"] + 15000,
            "angles": [float("inf")] * 15,
            "enabled": True,
            "mask": 32766,
            "imu_ok": 1,
            "watchdog": True,
            "posture_status": 257,
            "fused_gravity": [0.0, 0.0, -1.2],
            "servo_errors": [0] * 14 + [2],
            "gyro_corrected": [0] * 2,
        }.items():
            with self.subTest(key=key):
                self.start()
                self.assertEqual(self.add({**base, key: value})["observations"], 0)
                self.assertFalse(self.add(row(21))["timing_only"])

    def test_non_boolean_screen_or_missing_fields(self):
        for invalid in [None, 1, False]:
            self.start()
            self.assertEqual(
                self.clock.observe(row(20), screened=invalid)["reason"], "screen"
            )
            self.assertFalse(self.add(row(21))["timing_only"])
        for k in row(20):
            self.start()
            r = row(20)
            del r[k]
            self.assertEqual(self.add(r)["reason"], "invalid")

    def test_many_more_frames_cannot_invent_elapsed_time(self):
        self.start(0)
        for i in range(200):
            r = row(i)
            r["ns"] = i * 1_000_000
            self.assertFalse(self.add(r)["timing_only"])
