"""Synthetic edge brackets in arbitrary units of elapsed MCU microseconds."""

import json
import unittest

from m2_supply_trace import review


def example():
    """Toy data only. The plan values are not hardware limits."""
    common = {"capture": "synthetic-example", "axis": 1, "epoch": 3}
    return {
        "schema": "duckfoundry.supply-evidence/v1",
        "event": {
            **common,
            "previous": {"seq": 19, "mcu_us": 100, "valid": True, "code": 0},
            "current": {"seq": 20, "mcu_us": 140, "valid": True, "code": 2},
        },
        "plan": {
            "before_us": 30,
            "after_us": 30,
            "max_feedback_gap_us": 40,
            "max_clock_error_us": 1,
            "max_sample_gap_us": 12,
        },
        "external": {
            **common,
            "kind": "independent_axis_supply",
            "sync": "sample_edges_on_mcu",
            "sync_evidence": "synthetic-trigger",
            "calibration_evidence": "synthetic-reference",
            "absolute_error_mv": 2,
            "markers": [
                {"index": i, "low_us": i * 10 - 1, "high_us": i * 10 + 1, "valid": True}
                for i in range(6, 19)
            ],
            "samples": [
                {
                    "index": i,
                    "mv": 900 if i == 12 else 1000,
                    "valid": True,
                    "clipped": False,
                }
                for i in range(6, 19)
            ],
        },
    }


class SupplyTraceTests(unittest.TestCase):
    def check_rejection(self, case, reason):
        result = review(case)
        self.assertEqual(result["coverage"], "unknown")
        self.assertEqual(result["reason"], reason)
        self.assertNotIn("periods", result)
        self.assertNotIn("minimum_drop_lower_bound_mv", result)
        self.assertIsNone(result["root_cause"])
        self.assertIsNone(result["supply_normal"])
        self.assertIsNone(result["hardware_damage"])

    def test_brackets_dip_and_boundaries(self):
        result = review(example())
        self.assertEqual(result["coverage"], "aligned_samples_only")
        self.assertEqual(result["clock_error_bound_us"], 1)
        self.assertEqual(result["sample_gap_bound_us"], 12)
        self.assertEqual(result["assigned_sample_gap_bound_us"], 22)
        self.assertFalse(result["provenance_verified"])
        self.assertEqual(result["periods"]["between_feedback"]["samples"], 3)
        self.assertEqual(result["periods"]["before"]["samples"], 2)
        self.assertEqual(result["periods"]["after"]["samples"], 2)
        self.assertEqual(result["minimum_drop_lower_bound_mv"], 96)
        self.assertIsNone(result["root_cause"])
        self.assertIsNone(result["supply_normal"])
        self.assertIsNone(result["hardware_damage"])
        self.assertNotIn("synthetic", json.dumps(result))

    def test_ambiguous_baseline_can_erase_apparent_drop(self):
        for i in (1, 4):
            case = example()
            case["external"]["samples"][i]["mv"] = 400
            result = review(case)
            self.assertEqual(result["possible_before_minimum_mv"], 400)
            self.assertEqual(result["minimum_drop_lower_bound_mv"], 0)
            self.assertEqual(result["periods"]["before"]["minimum_mv"], 1000)

    def test_no_inference_from_flat_or_uncertain_signal(self):
        case = example()
        case["external"]["absolute_error_mv"] = 50
        self.assertEqual(review(case)["minimum_drop_lower_bound_mv"], 0)
        # At t=100 a voltage sample could fall on either side of the boundary.
        case["external"]["samples"][4]["mv"] = 0
        case["external"]["samples"][6]["mv"] = 1000
        self.assertEqual(
            review(case)["periods"]["between_feedback"]["minimum_mv"], 1000
        )
        self.assertIsNone(review(case)["supply_normal"])

    def test_reject_self_report_and_missing_external(self):
        case = example()
        case["external"]["kind"] = "servo_reply"
        self.check_rejection(case, "not_independent_supply")
        del case["external"]
        del case["plan"]
        self.check_rejection(case, "missing_independent_trace")

    def test_sync_and_calibration(self):
        for field, value, reason in [
            ("sync", "host_receipt", "unverified_sync"),
            ("sync_evidence", "", "missing_evidence_reference"),
            ("calibration_evidence", None, "missing_evidence_reference"),
            ("absolute_error_mv", -1, "invalid_integer"),
            ("capture", "other", "capture_mismatch"),
            ("axis", 2, "capture_mismatch"),
            ("epoch", 0, "capture_mismatch"),
        ]:
            with self.subTest(field=field):
                case = example()
                case["external"][field] = value
                self.check_rejection(case, reason)

    def test_sample_quality(self):
        for field, value, reason in [
            ("valid", False, "invalid_sample"),
            ("clipped", True, "invalid_sample"),
            ("index", 11, "noncontiguous_samples"),
            ("mv", True, "invalid_integer"),
            ("mv", float("nan"), "invalid_integer"),
        ]:
            with self.subTest(field=field):
                case = example()
                case["external"]["samples"][6][field] = value
                self.check_rejection(case, reason)
        case = example()
        del case["external"]["samples"][6]
        self.check_rejection(case, "noncontiguous_samples")
        case = example()
        case["external"]["samples"].pop()
        self.check_rejection(case, "window_not_bracketed")

    def test_clock_and_gap_budgets(self):
        case = example()
        case["plan"]["max_sample_gap_us"] = 11
        self.check_rejection(case, "samples_too_sparse")
        case = example()
        del case["external"]["markers"][6]
        self.check_rejection(case, "clock_too_uncertain")
        self.assertEqual(review(case)["clock_error_bound_us"], 11)
        self.assertEqual(review(case)["sample_gap_bound_us"], 22)
        case = example()
        del case["external"]["markers"][0]
        self.check_rejection(case, "clock_extrapolation")
        case = example()
        case["external"]["markers"][2]["low_us"] = 69
        self.check_rejection(case, "unordered_markers")

    def test_unassignable_alarm_window(self):
        case = example()
        case["external"]["markers"] = case["external"]["markers"][::12]
        case["plan"].update(max_clock_error_us=1000, max_sample_gap_us=1000)
        self.check_rejection(case, "ambiguous_or_empty_period")

    def test_feedback_must_identify_an_observed_bit_transition(self):
        for field, value, reason in [
            ("seq", 21, "feedback_gap"),
            ("valid", False, "unverified_feedback"),
            ("code", 1, "no_bit1_onset"),
            ("code", 255, "invalid_status"),
            ("code", 256, "invalid_status"),
            ("mcu_us", 99, "nonmonotonic_feedback"),
            ("mcu_us", 141, "feedback_too_sparse"),
        ]:
            with self.subTest(field=field):
                case = example()
                case["event"]["current"][field] = value
                self.check_rejection(case, reason)
        case = example()
        case["event"]["previous"].update(seq=2**32 - 1, code=1)
        case["event"]["current"].update(seq=0, code=3)
        self.assertEqual(review(case)["coverage"], "aligned_samples_only")
        case["event"]["previous"]["code"] = 2
        self.check_rejection(case, "no_bit1_onset")

    def test_missing_budgets_cannot_pass(self):
        for field in example()["plan"]:
            case = example()
            del case["plan"][field]
            self.check_rejection(case, "incomplete_evidence")
