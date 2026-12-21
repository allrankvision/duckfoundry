import unittest

import m2_yaw_direction as direction
from test_m2_yaw_turns import YAW, series


class Direction(unittest.TestCase):
    def test_alignment(self):
        rows = series()
        rows[24]["q"][YAW] = 1
        for r in rows:
            r["w"][2] = r["seq"] / 100
        rows[28]["t"][1] = 4
        (event,) = direction.extract("trial", rows, 0)
        self.assertTrue(event["down"] and event["target_change"])
        self.assertFalse(event["late"])
        self.assertEqual(event["dt"], [-25000, -15000, -5000, 5000, 15000, 25000])
        self.assertEqual(event["wave"], [i / 100 for i in range(23, 29)])
        (shifted,) = direction.extract("trial", rows, -1)
        self.assertFalse(shifted["target_change"])
        self.assertEqual(shifted["wave"][1:], event["wave"][:-1])
        with self.assertRaises(ValueError):
            direction.compare([("trial", rows)] * 2, 0)
        rows[23]["w"][2] = float("nan")
        with self.assertRaises(ValueError):
            direction.extract("trial", rows, 0)

    def test_whole_batch_excluded(self):
        events = [
            {"batch": b, "down": d, "rms": [x]}
            for b, d, x in [
                ("train", True, 4),
                ("train", False, 2),
                ("test", True, 1),
                ("test", True, 5),
            ]
        ]
        out = direction.score(events, "test", "rms")
        self.assertEqual(out, {"pooled_mse": 4, "direction_mse": 5, "skill": -0.25})
        with self.assertRaises(ValueError):
            direction.score(events[1:], "test", "rms")
        for e in events:
            e["rms"] = [1]
        self.assertIsNone(direction.score(events, "test", "rms")["skill"])

    def test_no_reversal(self):
        self.assertEqual(direction.extract("quiet", series(), 0), [])
        with self.assertRaises(ValueError):
            direction.compare([("quiet", series())], 0)
