"""Deterministic tests using the standard library and the public reduction."""

import json
from math import acos, cos, degrees, pi, sin
from pathlib import Path
from unittest import TestCase

from m2_sole_geometry_review import half_step, model_contrast, single_axis

DATA = json.loads(
    (
        Path(__file__).resolve().parents[1]
        / "datasets/hardware/sole-geometry-review-v1.json"
    ).read_text(encoding="utf-8")
)


class SoleReview(TestCase):
    def test_full_turn_bound_agrees_with_independent_dense_grid(self):
        for c, a, b in ((0.10, 0.5, -0.2), (-0.2, 0.1, 0.45), (0.02, -0.6, 0.5)):
            got = single_axis([c + a, c + b, c - a], 10)
            grid = max(
                c + a * cos(k * pi / 5000) + b * sin(k * pi / 5000)
                for k in range(10000)
            )
            self.assertAlmostEqual(
                got["lower_bound_deg"], degrees(acos(grid)), places=5
            )
            mirrored = single_axis([c + a, c - b, c - a], 10)
            self.assertAlmostEqual(
                got["lower_bound_deg"], mirrored["lower_bound_deg"], places=12
            )
            self.assertEqual(got["excluded_by_bound"], mirrored["excluded_by_bound"])

    def test_constant_axis_and_equality(self):
        self.assertFalse(single_axis([0.5, 0.5, 0.5], 60)["excluded_by_bound"])
        self.assertTrue(single_axis([0.5, 0.5, 0.5], 59)["excluded_by_bound"])
        self.assertEqual(single_axis([0, 1, 0], 0)["lower_bound_deg"], 0)

    def test_inconsistent_geometry_and_nonfinite_inputs(self):
        for values in (
            [1, 1, -1],
            [1, 2, 3],
            [0, False, 0],
            [float("nan"), 0, 0],
            [],
            None,
        ):
            with self.subTest(values=values), self.assertRaises(ValueError):
                single_axis(values, 10)
        for limit in (-1, 181, True, 10**500):
            with self.assertRaises(ValueError):
                single_axis([0, 0, 0], limit)

    def test_half_count_sample_boundaries(self):
        got = half_step(10, [9, 10], 10)
        self.assertFalse(got["classification_changes"])
        self.assertFalse(got["nominal_above_limit"])
        self.assertTrue(half_step(10, [11, 11], 10)["classification_changes"])
        self.assertEqual(half_step(11, [9, 12], 10), half_step(11, [12, 9], 10))
        for edges in (None, [1], [-1, 0], [0, float("nan")]):
            with self.assertRaises(ValueError):
                half_step(10, edges, 10)

    def test_archive_bounds_do_not_report_commands_or_load(self):
        inputs = DATA["static_screen"]
        results = [
            single_axis(v, inputs["limit_deg"]) for v in inputs["folded_cosines"]
        ]
        self.assertEqual(sum(r["excluded_by_bound"] for r in results), 2)
        self.assertEqual(
            sorted(round(r["lower_bound_deg"], 2) for r in results),
            [2.96, 3.01, 4.58, 13.84, 14.48],
        )
        for item in results:
            self.assertEqual(
                set(item),
                {
                    "lower_bound_deg",
                    "excluded_by_bound",
                    "independent_load",
                    "hardware_clearance",
                    "real_acceptance",
                },
            )
            self.assertIsNone(item["independent_load"])
            self.assertIs(item["hardware_clearance"], False)
            self.assertIs(item["real_acceptance"], False)

    def test_boundary_example_preserves_measured_screen_result(self):
        inputs = DATA["static_screen"]
        got = half_step(
            inputs["peak_sample_deg"],
            inputs["half_count_edges_deg"],
            inputs["limit_deg"],
        )
        self.assertTrue(got["nominal_above_limit"])
        self.assertTrue(got["classification_changes"])
        self.assertIsNone(got["independent_load"])

    def test_no_hits_do_not_imply_load_coverage(self):
        got = model_contrast(2, 0.8, no_screen_hit=2, first_hits=[])
        self.assertEqual(got["screen_hits"], 0)
        self.assertIsNone(got["lowest_first_fraction"])

    def test_zero_on_one_side_and_inclusive_boundary(self):
        got = model_contrast(
            2, 0.8, no_screen_hit=0, first_hits=[[1, 0.4, 0.4], [1, 0, 1]]
        )
        self.assertEqual(got["insufficient_at_first_hit"], 1)

    def test_missing_or_invalid_observations_rejected(self):
        for hits in (
            [],
            [None],
            [[0.8, 0.5]],
            [[1.1, 0.5, 0.5]],
            [[1, 0.5, -1]],
            [[1, False, 0.5]],
            [[1, 1.0e308, 1.0e308]],
            [[1, 1, 10**500]],
        ):
            with self.subTest(hits=hits), self.assertRaises(ValueError):
                model_contrast(1, 0.8, no_screen_hit=0, first_hits=hits)

    def test_model_counterexamples_remain_distinct_from_physical_trials(self):
        data = DATA["model_only"]
        for name, expected in (
            ("initial_unpowered", (30, 21, 0.605951)),
            ("early_powered", (43, 12, 0.661269)),
        ):
            got = model_contrast(data["runs"], data["minimum_fraction"], **data[name])
            self.assertEqual(got["screen_hits"], expected[0])
            self.assertEqual(got["insufficient_at_first_hit"], expected[1])
            self.assertAlmostEqual(got["lowest_first_fraction"], expected[2], places=5)
            self.assertEqual(got["source"], "model")
            self.assertIs(got["hardware_clearance"], False)
            self.assertIs(got["real_acceptance"], False)
