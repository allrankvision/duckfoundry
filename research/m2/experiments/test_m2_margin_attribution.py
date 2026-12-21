import unittest

import numpy as np
from m2_gravity_margin import unit
from m2_margin_attribution import adjusted, leg_terms, split_inputs, transfer_offset


class Attribution(unittest.TestCase):
    def setUp(self):
        self.chains = [
            [(j, [0.001, 0.0, 0.0], np.eye(3)) for j in [*range(i, i + 5), None]]
            for i in (0, 5)
        ]
        self.g = unit([[0.1, 0, -1], [0, 0.2, -1]])
        self.q = np.zeros((2, 15))
        self.g2 = unit(self.g + [0.02, 0.01, 0])
        self.q2 = self.q.copy()
        self.q2[:, 1] = [1, 2]
        self.q2[:, 7] = [3, 4]
        self.data = (self.g, self.q, self.g2, self.q2)

    def test_both_decompositions_close_per_frame(self):
        a, b, gravity, joints = split_inputs(self.chains, *self.data)
        np.testing.assert_allclose(b - a, gravity + joints, atol=1e-11)
        for side, j in enumerate([1, 2]):
            terms = leg_terms(self.chains, *self.data, side)
            np.testing.assert_allclose(terms.sum(1), (b - a)[:, side], atol=1e-10)
            np.testing.assert_allclose(terms[:, 5], gravity[:, side], atol=1e-10)
            np.testing.assert_allclose(terms[:, j], joints[:, side], atol=1e-10)
            np.testing.assert_allclose(np.delete(terms, [j, 5], axis=1), 0, atol=1e-10)

    def test_fit_on_first_does_not_reuse_second(self):
        shift = transfer_offset(*(x[:1] for x in self.data))
        g, q = adjusted(self.g2, self.q2, shift)
        np.testing.assert_allclose(g[0], self.g[0], atol=1e-12)
        np.testing.assert_allclose(q[0], self.q[0])
        self.assertEqual(q[1, 1], 1)
        self.assertEqual(self.q2[1, 1], 2)

    def test_refuse_broadcast_or_upside_down(self):
        with self.assertRaises(ValueError):
            split_inputs(self.chains, self.g[:1], *self.data[1:])
        with self.assertRaises(ValueError):
            transfer_offset(-self.g, *self.data[1:])
        with self.assertRaises(ValueError):
            leg_terms(self.chains, *self.data, 2)
