import unittest

import m2_last_pick as pick


class Opportunity(unittest.TestCase):
    def test_signed_rate_brackets(self):
        for factor in (990, 1000, 1010):
            for delta in (-50000, -1, 0, 1, 50000):
                # Both anchors bracket the same MCU instant. The host
                # origin has no relationship to that device timestamp.
                origin = 10**16
                lo, hi = pick.interval(
                    origin + delta * factor, [(origin, 80000)], [(origin, 80000)], 10000
                )
                self.assertLessEqual(lo, 80000 + delta)
                self.assertGreaterEqual(hi, 80000 + delta)
                self.assertEqual(pick.locate((lo, hi), lo), "unknown")
                self.assertEqual(pick.locate((lo, hi), hi), "unknown")
        self.assertEqual(pick.locate((4, 6), 7), "before")
        self.assertEqual(pick.locate((4, 6), 3), "after")

    def test_reject_inconsistent_anchor(self):
        for ppm in (0, -1, True, 100001):
            with self.assertRaises(ValueError):
                pick.interval(10000, [(10000, 500)], [(10000, 2)], ppm)

    def test_keep_first_and_second_packet_separate(self):
        a, b = (31, 2, 10, 9), (34, 3, 11, 17)
        rows = [(1, 2, 8, 10, []), (20, 21, 22, 23, []), (35, 36, 37, 38, [a, b])]
        before = pick.shift(rows, 1, 20)
        self.assertEqual(before[1][-1], [(20, 2, 10, 9)])
        self.assertEqual(before[2][-1], [b])
        self.assertEqual(pick.shift(rows, 1, 24)[2][-1], [(24, 2, 10, 9), b])
        self.assertEqual(rows[2][-1], [a, b])
        for t in (9, 10, 21, 22, 23, 32):
            with self.assertRaises(ValueError):
                pick.shift(rows, 1, t)
        with self.assertRaises(ValueError):
            pick.shift(before, 1, 19)
