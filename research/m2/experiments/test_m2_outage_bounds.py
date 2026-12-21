"""Independent small-state enumeration and archive checks."""
import itertools
import unittest

import m2_outage_bounds as out


class BoundsTest(unittest.TestCase):
    def test_exhaustive(self):
        # B incomplete, G complete clean, A complete with anomaly.
        for tail in itertools.product("BGA", repeat=6):
            s = "GGB" + "".join(tail)
            reports = [(i, i - s[:i].count("G")) for i in (4, 6)]
            pairs = [(i, i - s[:i].count("B"), s[:i].count("B")) for i in (7, 9)]
            r = out.bounds(3, reports, pairs)
            longest = max(len(list(v)) for k, v in itertools.groupby(s) if k == "B")
            self.assertLessEqual(r["longest_incomplete_at_least"], longest)
            self.assertTrue(all(k == "B" for k in s[r["last_complete_at_most"]:]))
            self.assertEqual(r["complete_after_first"], sum(k != "B" for k in tail))

    def test_invalid(self):
        with self.assertRaises(ValueError):
            out.bounds(10, [(11, 1)], [(12, 9, 3)])
        with self.assertRaises(ValueError):
            out.bounds(1, [(2, 1)], [(out.MOD, 1, out.MOD - 1)])
        with self.assertRaises(ValueError):
            out.imu_errors(10, 8)

    def test_init(self):
        for successes in range(1, 7):
            for failed in range(4):
                for readings in (3, 10):
                    r = out.imu_errors(successes + failed, failed + (successes - 1) * readings)
                    self.assertGreaterEqual(failed, r["failed_init_at_least"])

    def test_wrap(self):
        self.assertEqual(out.offsets((1, out.MOD - 15000), 2, 3000),
                         {0: 8000 - out.MOD, 1: 8000})

    def test_archive(self):
        r = out.review()
        self.assertEqual(r["survey"]["known_suffix"], 336)
        self.assertEqual(r["survey"]["complete_after_first"], 306)
        self.assertEqual(r["survey"]["longest_incomplete_at_least"], 16264)
        self.assertEqual(r["imu_b"]["failed_init_at_least"], 24708)


if __name__ == "__main__":
    unittest.main()
