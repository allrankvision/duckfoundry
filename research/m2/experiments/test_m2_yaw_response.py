import unittest

import numpy as np
from m2_yaw_response import compare_pair, harmonic


class YawResponse(unittest.TestCase):
    def test_clocks_and_trend(self):
        t = np.arange(-510, 6) * 0.002
        u = np.arange(-100, 1) * 0.01 + 0.001

        def signal(x):
            return 1 + 0.2 * x + np.sin(10 * np.pi * x)

        self.assertAlmostEqual(abs(harmonic(u, signal(u), 5) + 1j), 0)
        p = compare_pair(t, -signal(t), signal(t), (u, signal(u)), 5)
        self.assertGreater(p["original_error"], 1.99)
        self.assertLess(p["driven_error"], 0.001)
        with self.assertRaises(ValueError):
            compare_pair(t[:-6], signal(t[:-6]), signal(t[:-6]), (u, signal(u)), 5)

    def test_invalid(self):
        for t in (
            np.arange(10) * 0.01,
            np.zeros(100),
            np.arange(100) * 0.1,
            np.full(100, np.nan),
        ):
            with self.assertRaises(ValueError):
                harmonic(t, np.zeros_like(t), 5)
