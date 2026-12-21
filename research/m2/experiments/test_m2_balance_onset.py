import unittest

from m2_balance_onset import first_eligible


class TestOnset(unittest.TestCase):
    def setUp(self):
        self.args = [list(range(63)), *[list(range(0, 630000, 10000)) for _ in range(2)],
                     [True] * 63, [True] * 63]

    def test_both_clocks(self):
        self.assertEqual(first_eligible(*self.args), 30)
        for clock in (1, 2):
            self.args[clock][30] -= 1
            self.assertEqual(first_eligible(*self.args), 31)
            self.args[clock][30] += 1

    def test_either_reset_and_first_only(self):
        for gate in (3, 4):
            self.args[gate][30] = self.args[gate][62] = False
            self.assertEqual(first_eligible(*self.args), 61)
            self.args[gate][30] = self.args[gate][62] = True
        self.args[4][::10] = [False] * 7
        self.assertIsNone(first_eligible(*self.args))

    def test_reject_even_after_onset(self):
        for col, value in enumerate((65, 610000, 610000, float("nan"), 1)):
            args = [x[:] for x in self.args]
            args[col][-1] = value
            with self.assertRaises(ValueError):
                first_eligible(*args)
        self.args[1].pop()
        with self.assertRaises(ValueError):
            first_eligible(*self.args)
        with self.assertRaises(ValueError):
            first_eligible(*[[] for _ in range(5)])
