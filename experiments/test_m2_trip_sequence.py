"""Offline regression on deidentified test-bus projections."""

import json
import unittest
from pathlib import Path

from m2_trip_sequence import COLUMNS, REPEAT_COLUMNS, review, review_repeat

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


class RepeatSignals(unittest.TestCase):
    def test_paired_injections(self):
        data = json.loads(DATA.with_name("restart-interlock-v1.json").read_bytes())
        self.assertEqual(data["columns"], list(REPEAT_COLUMNS))
        self.assertEqual(data["source"], "model")
        cases = data["cases"]
        reports = [review_repeat(c["spans"], c["slots"]) for c in cases]
        self.assertEqual(len(reports), 24)
        self.assertEqual(sum(bool(r["old_conflict_slots"]) for r in reports), 7)
        self.assertEqual(sum(r["old_conflict_slots"] for r in reports), 532)
        self.assertFalse(any(r["revised_conflict_slots"] for r in reports))
        self.assertEqual(sum(r["first_fault_slot"] == 1 for r in reports), 17)
        self.assertEqual(sum(r["first_fault_slot"] is None for r in reports), 7)
        self.assertFalse(any(r["powered_slots_after_mark"] for r in reports))
        self.assertEqual(sum(c["power_edge_before_reply"] for c in cases), 2)
        self.assertEqual(sum(c["repeat_attempted"] for c in cases), 12)
        self.assertFalse(any(c["repeat_accepted"] for c in cases))
        for r in reports:
            self.assertFalse(r["real_acceptance"] or r["hardware_clearance"])
            self.assertFalse(r["physical_release_confirmed"])

    def test_idle_without_reference_is_insufficient(self):
        rows = [[0, 3, 0, 0, 0, 1, 0, 0, 1], [3, 2, 0, 0, 0, 1, 1, 1, 1]]
        r = review_repeat(rows, 5)
        self.assertEqual(r["old_conflict_slots"], 0)
        self.assertEqual(r["revised_conflict_slots"], 3)

    def test_power_already_applied_on_marked_slot(self):
        rows = [[0, 2, 1, 1, 0, 0, 0, 0, 0], [2, 4, 8, 0, 1, 0, 0, 0, 0]]
        r = review_repeat(rows, 6)
        self.assertEqual(r["powered_slots_after_mark"], 1)
        self.assertEqual(r["first_fault_slot"], 2)

    def test_session_fault_and_non_idle_each_veto_a_ready_reference(self):
        rows = [[0, 1, 0, 0, 1, 1, 1, 1, 1], [1, 1, 5, 0, 0, 1, 1, 1, 1]]
        result = review_repeat(rows, 2)
        self.assertEqual(result["revised_conflict_slots"], 2)
        self.assertEqual(result["first_fault_slot"], 0)

    def test_no_gaps_or_truncation(self):
        part = [0, 3, 0, 0, 0, 0, 0, 0, 0]
        for start in (0, 2, 4):
            with self.assertRaises(ValueError):
                review_repeat([part, [start, *part[1:]]], 7)
        for total in (0, 2, 4, True):
            with self.assertRaises(ValueError):
                review_repeat([part], total)

    def test_invalid_states_and_types(self):
        for column, value in ((0, False), (1, 0), (2, 10), (3, 1.0), (6, 1), (8, 2)):
            row = [0, 1, 0, 0, 0, 0, 0, 0, 0]
            row[column] = value
            with self.assertRaises(ValueError):
                review_repeat([row], 1)
