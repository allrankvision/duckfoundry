"""Synthetic event windows exercise sequence and axis attribution."""

import unittest

from m2_response import TICK, metrics


def window():
    return {
        i: {
            "seq": i + 1000,
            "sample_us": (i + 1000) * 10000,
            "imu_us": (i + 1000) * 10000 - 100,
            "posture_status": 258,
            "enabled": True,
            "mask": 32767,
            "imu_ok": True,
            "servo_errors": [0] * 15,
            "watchdog": False,
            "gyro_corrected": [0] * 3,
            "imu_acc_ms2": [0, 0, -9.8],
            "angles": [0] * 15,
            "targets": [0] * 15,
            "knee_load_raw": [0] * 2,
        }
        for i in range(-63, 13)
    }


class Response(unittest.TestCase):
    def test_signs_and_motor_order(self):
        z = window()
        z[0]["gyro_corrected"][0] = 3
        z[-2]["angles"][2] = TICK
        z[1]["targets"][9] = 3 * TICK
        z[2]["imu_acc_ms2"][0] = 0.2
        r = metrics(z)
        self.assertEqual((r["first_encoder_frame"], r["first_target_frame"]), (-2, 1))
        self.assertEqual((r["encoder_axes"], r["target_axes"]), ("12", "24"))
        self.assertEqual((r["encoder_pre_ticks"], r["target_post_ticks"]), (1, 3))
        self.assertEqual(r["peak_accel_delta_m_s2"], 0.2)
        self.assertIsNone(r["first_knee_raw_frame"])

    def test_missing_or_bad_sample(self):
        for change in [
            {"mask": 0},
            {"enabled": False},
            {"seq": 1002},
            {"imu_us": 0},
            {"angles": [0] * 14},
            {"gyro_corrected": [0, 0, float("nan")]},
        ]:
            z = window()
            z[0].update(change)
            with self.assertRaises(ValueError):
                metrics(z)
