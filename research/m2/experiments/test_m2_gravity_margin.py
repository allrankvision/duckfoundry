import unittest

import numpy as np
from m2_gravity_margin import angle, geometry, margins, pitch, unit


class GravityMargin(unittest.TestCase):
    def test_signed_angle_and_gap(self):
        g = np.array([0.0, 0.0, -1.0])
        delta = np.array([100.0, 0.0, 0.0])
        l = pitch(g, 5.8)
        r = pitch(g, -3.0)
        np.testing.assert_allclose(
            margins(g, l, r, delta), [0.2, 3, np.degrees(np.arcsin(0.04))], atol=1e-10
        )
        self.assertLess(margins(pitch(g, -0.25), l, r, delta)[0], 0)
        self.assertGreater(margins(pitch(g, 0.25), l, r, delta)[0], 0)
        for sign in (-1, 1):
            u = pitch(g, sign * np.degrees(np.arcsin(0.04)))
            self.assertAlmostEqual(margins(u, l, r, delta)[2], 0.0)
            self.assertLess(margins(pitch(g, sign * 3), l, r, delta)[2], 0)
        self.assertEqual(margins(g, l, r, np.array([0, 0, 4]))[2], 180)

    def test_shared_rotation_and_positive_scale(self):
        xyz = np.eye(3)
        g = unit(xyz + [1, 2, 3])
        base = margins(g, xyz, xyz[::-1], 100 * xyz)
        np.testing.assert_allclose(
            margins(
                2 * pitch(g, 20),
                pitch(xyz, 20),
                pitch(xyz[::-1], 20),
                pitch(100 * xyz, 20),
            ),
            base,
            atol=1e-9,
        )

    def test_geometry_axes_and_offsets(self):
        chains = [
            [(j, [0.001, 0.0, 0.0], np.eye(3)) for j in [*range(i, i + 5), None]]
            for i in (0, 5)
        ]
        q = np.zeros((2, 15))
        q[1, 0] = 90
        (l, p), (r, b) = geometry(chains, q)
        self.assertAlmostEqual(angle(l[1], r[1]), 90.0)
        np.testing.assert_allclose(p[1] - 3.07 * l[1], [1, 5, 0], atol=1e-9)
        np.testing.assert_allclose(b[1] - 3.07 * r[1], [6, 0, 0], atol=1e-9)
        with self.assertRaises(ValueError):
            list(geometry(chains[::-1], q))

    def test_invalid_vectors(self):
        for v in [[0, 0, 0], [1, np.nan, 2], [np.inf, 0, 1]]:
            with self.assertRaises(ValueError):
                unit(v)
