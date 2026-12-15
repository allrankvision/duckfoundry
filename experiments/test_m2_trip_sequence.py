"""Offline regression on deidentified test-bus projections."""

import json
import unittest
from pathlib import Path

from m2_trip_sequence import COLUMNS, review

DATA = Path(__file__).resolve().parents[1] / "datasets/hardware/trip-sequence-v1.json"


class TripSequence(unittest.TestCase):
    def setUp(self):
        self.data = json.loads(DATA.read_bytes())
        self.rows = self.data["cases"][0]["rows"]

    def test_recorded_windows(self):
        self.assertEqual(self.data["columns"], list(COLUMNS))
        results = []
        for case in self.data["cases"]:
            actual = review(case["rows"])
            self.assertEqual(actual, case["review"])
            self.assertFalse(actual["real_acceptance"] or actual["hardware_clearance"])
            self.assertFalse(actual["physical_release_confirmed"])
            self.assertTrue(actual["full_counter_sequence"])
            self.assertEqual(actual["slots_to_fault"], 1)
            results.append(actual)
        self.assertEqual(len(results), 8)
        self.assertEqual(sum(r["bit1_rows"] for r in results), 6)
        self.assertEqual(sum(r["enabled_at_event"] for r in results), 6)
        self.assertEqual(sum(r["incomplete_masks"] for r in results), 1)

    def test_missing_event_or_latch(self):
        for window in ([], self.rows[:1]):
            with self.assertRaises(ValueError):
                review(window)

    def test_truncated_recovery(self):
        for n in (2, 31, 32, 45):
            self.assertFalse(review(self.rows[:n])["full_counter_sequence"])

    def test_reject_bad_counter_rows(self):
        for value in (-1, True, None, 1.5, 2**32):
            self.rows[0][0] = value
            with self.assertRaisesRegex(ValueError, "Invalid event row"):
                review(self.rows)

    def test_wrap(self):
        expected = review(self.rows)
        for r in self.rows:
            for i in (0, 1, 7, 8):
                r[i] = (r[i] - 2) % 2**32
        self.assertEqual(review(self.rows), expected)

    def test_missing_slot(self):
        for i in (0, 1):
            self.rows[3][i] += 1
            with self.assertRaisesRegex(ValueError, "Discontinuous"):
                review(self.rows)
            self.rows[3][i] -= 1

    def test_reenable_or_lost_cause(self):
        for index, value in ((3, 1), (2, 7), (6, 0), (6, 37)):
            previous = self.rows[15][index]
            self.rows[15][index] = value
            with self.assertRaises(ValueError):
                review(self.rows)
            self.rows[15][index] = previous

    def test_premature_gain_write(self):
        self.rows[31][8] = 1
        with self.assertRaisesRegex(ValueError, "recovery order"):
            review(self.rows)

    def test_interrupted_sweep(self):
        self.rows[17][7] -= 1
        with self.assertRaisesRegex(ValueError, "recovery order"):
            review(self.rows)

    def test_extra_gain_write(self):
        extra = self.rows[-1].copy()
        extra[0] += 1
        extra[1] += 10000
        extra[8] += 1
        with self.assertRaisesRegex(ValueError, "Extra gain write"):
            review(self.rows + [extra])
