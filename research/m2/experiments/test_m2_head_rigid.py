import unittest

import m2_head_rigid as rigid
import numpy as np


class Rigid(unittest.TestCase):
    def setUp(self):
        self.t = np.arange(360) / 30
        self.signal = np.sin(self.t * 10 * np.pi)
        self.xy = np.zeros((360, 9, 2))

    def test_rotation_can_pass_screen(self):
        # Rotation about trunk with fixed background and feet.
        p = rigid.CENTERS[:5] - rigid.CENTERS[3:5].mean(axis=0)
        angle = self.signal * 0.001
        c, s = np.cos(angle), np.sin(angle)
        self.xy[:, :5] = p @ np.stack([c, s, -s, c], axis=1).reshape(-1, 2, 2) - p
        for row in rigid.analyze(self.t, self.xy):
            self.assertTrue(row["selected"])
            self.assertLess(row["cross_error_floor_px"], 1e-12)

    def test_independent_translation(self):
        self.xy[:, :3, 0] = self.signal[:, None] * 0.35
        for row in rigid.analyze(self.t, self.xy):
            self.assertTrue(row["selected"])
            self.assertGreater(row["cross_error_floor_px"], 0.05)
            self.assertLess(row["head_only_px"], 1e-12)
            self.assertEqual(row["body_only_px"], 0)

    def test_bounded_point_errors(self):
        angles = np.random.default_rng(32).uniform(0, 2 * np.pi, (360, 9))
        xy = 0.04 * np.stack([np.sin(angles), np.cos(angles)], axis=-1)
        for row in rigid.analyze(self.t, xy):
            self.assertLessEqual(row["cross_error_floor_px"], 0.04 + 1e-12)
        xy[0, 0, 0] = np.nan
        with self.assertRaises(ValueError):
            rigid.rigidity(xy[:30])
