import unittest

from m2_hip_pulses import hip_pulses


class Pulses(unittest.TestCase):
    def setUp(self):
        self.rows = [
            {
                "seq": i,
                "epoch": 1,
                "sample_us": i * 10000,
                "imu_us": i * 10000,
                "gyro_corrected": [0, 0, 0],
                "targets": [0] * 15,
                "mask": 32767,
                "imu_ok": True,
                "watchdog": False,
                "enabled": True,
                "servo_errors": [0] * 15,
                "posture_status": 258,
            }
            for i in range(32)
        ]
        self.rows[16]["targets"][2] = -2 * 360 / 4095
        self.rows[16]["targets"][7] = 2 * 360 / 4095

    def test_boundaries(self):
        for i, speed in [(5, 10), (15, 2), (25, 3), (26, 10)]:
            self.rows[i]["gyro_corrected"][0] = speed
        (x,) = hip_pulses(self.rows)
        self.assertEqual((x["seq"], x["pre"]["dps"], x["post"]["dps"]), (15, 2, 3))

    def test_shape(self):
        self.rows[17]["targets"] = self.rows[16]["targets"]
        self.assertFalse(hip_pulses(self.rows))
        self.rows[17]["targets"] = [0] * 15
        self.rows[16]["targets"][7] = 0
        self.assertFalse(hip_pulses(self.rows))

    def test_bad_window(self):
        for rows in (self.rows[:25], self.rows[6:], self.rows[:9] + self.rows[10:]):
            with self.assertRaises(ValueError):
                hip_pulses(rows)
        self.rows[14]["imu_us"] = 130000
        with self.assertRaises(ValueError):
            hip_pulses(self.rows)
