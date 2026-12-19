"""Counterfactual replay and boundary tests, using no device interfaces."""

import json
import unittest
from pathlib import Path

from m2_descent_review import COLUMNS, STEP_US, review

DATA = Path(__file__).resolve().parents[1] / "datasets/hardware/descent-pulses-v1.json"


class DescentReview(unittest.TestCase):
    def setUp(self):
        data = json.loads(DATA.read_bytes())
        self.assertEqual(data["columns"], list(COLUMNS))
        self.assertEqual(data["step_us"], STEP_US)
        self.assertEqual(data["source"], "model")
        self.cases = data["cases"]

    @staticmethod
    def expand(capture):
        return [row[2:] for row in capture["spans"] for _ in range(row[1])]

    def test_identical_inputs_until_first_transition(self):
        self.assertEqual(len(self.cases), 5)
        for pair in self.cases.values():
            a, b = self.expand(pair["previous"]), self.expand(pair["revised"])
            self.assertEqual(a, b[: len(a)])
            for x in pair.values():
                result = review(x["spans"], x["count"], x["start_lower"])
                self.assertEqual(x["review"], result)
                self.assertFalse(result["real_acceptance"])
                self.assertFalse(result["hardware_clearance"])
                self.assertFalse(result["physical_support_verified"])

    def test_withdrawal_and_false_standing(self):
        for name, age in (
            ("early_then_cancel", 10_560_000),
            ("withdraw_last_pulse", 20_000),
            ("false_standing_and_early_request", 500_000),
        ):
            pair = self.cases[name]
            previous = pair["previous"]["review"]
            self.assertTrue(previous["descent_without_current_request"])
            self.assertEqual(previous["last_request_age_us"], age)
            self.assertFalse(pair["revised"]["start_lower"])
        early = self.cases["false_standing_and_early_request"]["previous"]["review"]
        self.assertTrue(early["descent_before_minimum_hold"])
        self.assertEqual(early["hold_us"], 1_700_000)

    def test_normal_request_and_no_request(self):
        for item in self.cases["renewed_request"].values():
            self.assertTrue(item["start_lower"])
            self.assertEqual(item["review"]["last_request_age_us"], 0)
            self.assertEqual(item["review"]["hold_us"], 11_760_000)
        for item in self.cases["no_request"].values():
            self.assertFalse(item["start_lower"])
            self.assertIsNone(item["review"]["last_request_age_us"])

    def test_elapsed_time_not_sample_count(self):
        for n in (500, 501):
            result = review([[0, n, 1, 1]], n, True)
            self.assertEqual(result["descent_before_minimum_hold"], n == 500)
        for n in (25, 26):
            result = review([[0, n, 1, 1]], n, True)
            self.assertEqual(result["descent_without_half_second_signal"], n == 25)

    def test_restart_standing_clock_after_negative(self):
        history = [[0, 501, 0, 1], [501, 1, 0, 0], [502, 1, 1, 1]]
        r = review(history, 503, True)
        self.assertEqual(r["standing_signal_us"], 0)
        self.assertTrue(r["descent_without_half_second_signal"])

    def test_missing_and_overlapping_slots(self):
        for other in (0, 2, 4):
            with self.assertRaises(ValueError):
                review([[0, 3, 0, 0], [other, 3, 1, 1]], 6, True)
        for n in (0, 2, 4, True):
            with self.assertRaises(ValueError):
                review([[0, 3, 0, 0]], n, True)

    def test_invalid_signal_types(self):
        for row in ([0, 1, True, 0], [0, 1, 0, 2], [0, 0, 1, 1], [0, 1, 1]):
            with self.assertRaises(ValueError):
                review([row], 1, False)
        with self.assertRaises(ValueError):
            review([[0, 1, 0, 1]], 1, 1)
