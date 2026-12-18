"""Offline window scoring for MCU traces. No device or simulator access."""

import unittest

from m2_bus_review import motion_windows


def interval(phase, start, frames):
    return [
        {
            "seq": i,
            "sample_us": (0xFFFF0000 + 10000 * i) & 0xFFFFFFFF,
            "imu_us": (0xFFFF0000 + 10000 * i - 5000) & 0xFFFFFFFF,
            "fused_gravity": [0, 0, -1],
            "posture_status": phase,
            "geo": {
                "flat": True,
                "high": phase in (258, 259),
                "low": phase in (260, 265),
                "height_mm": 70.9,
                "gap_mm": 1.0,
                "speed_dps": 0.1,
            },
        }
        for i in range(start, start + frames)
    ]


class BusWindows(unittest.TestCase):
    def setUp(self):
        self.on = (
            interval(257, 0, 5)
            + interval(258, 5, 1000)
            + interval(259, 1005, 600)
            + interval(260, 1605, 300)
            + interval(265, 1905, 1)
        )
        self.off = interval(265, 1906, 301)

    def test_boundary_and_clock_wrap(self):
        w = motion_windows(self.on, self.off)
        self.assertTrue(w["planned_release"])
        self.assertEqual(w["qualified_stand_before_descent_us"], 10_000_000)
        self.assertEqual(w["qualified_seat_before_release_us"], 3_000_000)
        self.assertEqual(w["low_after_release_us"], 3_000_000)

    def test_unqualified_end_frame_resets_dwell(self):
        self.on[1005]["geo"]["high"] = False
        self.on[-1]["geo"]["low"] = False
        w = motion_windows(self.on, self.off)
        self.assertEqual(w["qualified_stand_before_descent_us"], 0)
        self.assertEqual(w["qualified_seat_before_release_us"], 0)

    def test_fault_does_not_count_as_descent(self):
        on = self.on[:1005] + interval(264, 1005, 1)
        w = motion_windows(on, self.off)
        self.assertFalse(w["planned_release"])
        self.assertEqual(w["qualified_stand_before_descent_us"], 0)
        self.assertEqual(w["qualified_seat_before_release_us"], 0)

    def test_loss_of_support_stops_observation(self):
        self.off[1]["geo"]["flat"] = False
        self.assertEqual(motion_windows(self.on, self.off)["low_after_release_us"], 0)
