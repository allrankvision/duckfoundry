"""Boundary cases, independent of device data."""
import unittest

import m2_link_spacing as spacing


def row(command, source, status, tick):
    return command, source, 0, command * 1000, command * 1000 + 1, status, tick


class SpacingTest(unittest.TestCase):
    def test_gap_edges(self):
        self.assertEqual([spacing.bucket(n) for n in
                          (9_999_999, 10_000_000, 13_999_999, 14_000_000)],
                         ["lt10", "10to14", "10to14", "ge14"])

    def test_same_source_is_not_a_skip(self):
        a = row(1, 10, "observed", 12)
        b = row(2, 10, "observed", 13)
        self.assertEqual(spacing.classify(a, b), "observed_pair")

    def test_hidden_and_missing_distinct(self):
        a = row(1, 10, "observed", 12)
        b = row(2, 11, "skipped", None)
        c = row(3, 12, "observed", 14)
        self.assertEqual(spacing.classify(a, b), "right_skipped")
        self.assertEqual(spacing.classify(b, c), "left_skipped")
        self.assertEqual(spacing.classify(a, row(2, 11, "inferred", 13)), "inferred_pair")
        for invalid in (c, row(2, 11, "inferred", None), row(2, 11, "observed", 12)):
            with self.assertRaises(ValueError):
                spacing.classify(a, invalid)

    def test_wrap(self):
        a, b = [0, 2**32 - 500, 0, 0, 0, 0, 3000], [0, 9500, 0, 0, 0, 0, 4000]
        self.assertEqual(spacing.take_gap(a, b), (5999, 13001))
        with self.assertRaises(ValueError):
            spacing.take_gap(b, a)

    def test_rate_and_quantization(self):
        gap = (6000, 13000)
        self.assertEqual(spacing.spread(6000 * 950 - 4000, gap), (0, 0))
        self.assertEqual(spacing.spread(13000 * 1050 + 4000, gap), (0, 0))
        self.assertEqual(spacing.spread(13001 * 1050 + 4000, gap), (0, 1))
        self.assertEqual(spacing.spread(5999 * 950 - 4000, gap), (1, 0))


if __name__ == "__main__":
    unittest.main()
