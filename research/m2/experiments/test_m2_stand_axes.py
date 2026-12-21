import unittest

import numpy as np
from m2_stand_axes import best_windows, components


class Axes(unittest.TestCase):
    def setUp(self):
        self.rows = [
            {
                "seq": i,
                "held": i * 10000,
                "sample": i * 10000 + 5000,
                "imu": i * 10000,
                "still": True,
                "g": [0, 0, -1],
                "w": [0, 0, 0],
            }
            for i in range(1002)
        ]

    def test_independent_minima(self):
        self.rows[0]["w"] = [0, 4, 0]
        self.rows[-1]["w"] = [0, 0, 3]
        result = best_windows(self.rows)
        self.assertEqual(result["windows"], 2)
        self.assertEqual(result["original"]["dps"], 3)
        self.assertEqual(result["without_vertical"]["start"], 1)
        self.assertEqual(result["without_pitch"]["start"], 0)

    def test_clocks_and_gates(self):
        self.rows[1000]["imu"] -= 1
        self.assertEqual(best_windows(self.rows[:-1]), {"windows": 0})
        self.rows[700]["still"] = False
        self.assertEqual(best_windows(self.rows), {"windows": 0})
        self.rows[999]["seq"] += 1
        with self.assertRaises(ValueError):
            best_windows(self.rows)

    def test_basis(self):
        np.testing.assert_allclose(
            components([[0, -3, -4]], [[1, 3, 4]]), [[1, 0, 5]], atol=1e-10
        )
        for g in ([0, 0, 0], [0, 1, 0], [0, 0, float("nan")]):
            with self.assertRaises(ValueError):
                components([g], [[1, 0, 0]])
