import unittest

from m2_gap_age import classify


class GapAge(unittest.TestCase):
    def setUp(self):
        self.rows = [
            (9900, 9999, 10000, 10000, [(9900, 1, 2999, 0)]),
            (19900, 19999, 20000, 20000, []),
            (29900, 29999, 30000, 30000, [(29900, 2, 3001, 20000)]),
        ]
        self.events = [(3000, 10000, 30001), (3001, 20000, 40001), (3002, 30000, 50001)]

    def test_gap_does_not_refresh_prior_basis(self):
        result = classify(0, self.rows, {3000}, self.events)
        self.assertEqual([r["old_age_us"] for r in result], [None, 20000, 30000])
        self.assertEqual([r["selected_age_us"] for r in result], [10000, 20000, 10000])
        self.assertTrue(all(r["guard_permitted"] for r in result))

    def test_unpublished_or_relabelled_source(self):
        with self.assertRaises(ValueError):
            classify(0, self.rows, {3001}, self.events)
        self.rows[2][-1][0] = (29900, 2, 3001, 10000)
        with self.assertRaises(ValueError):
            classify(0, self.rows, {3000}, self.events)

    def test_replacement_cannot_hide_prior_expiry(self):
        rows = self.rows[:2] + [(74998, 74999, 74999, 75000, [(74998, 2, 3001, 20000)])]
        self.assertFalse(
            classify(0, rows, {3000}, self.events[:2])[-1]["guard_permitted"]
        )
        with self.assertRaises(ValueError):
            classify(0, rows, {3000}, self.events[:2] + [(3002, 75000, 95000)])

    def test_overwrite_or_bad_deadline(self):
        with self.assertRaises(ValueError):
            classify(0, self.rows, {3000}, self.events[:2] + [(3002, 30000, 50000)])
        self.rows[2][-1].append((29901, 3, 3001, 20000))
        with self.assertRaises(ValueError):
            classify(0, self.rows, {3000}, self.events)
