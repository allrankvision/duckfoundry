"""No hardware or physics engine required."""

import json
from pathlib import Path
from unittest import TestCase

from m2_contact_load import floor_loads, foot_load


class ContactLoad(TestCase):
    def test_observed_conflicts_keep_their_raw_load_and_original_blocker(self):
        path = (
            Path(__file__).resolve().parents[1]
            / "datasets/hardware/model-contact-diagnostic-v1.json"
        )
        data = json.loads(path.read_bytes())
        weight = data["point_reconstruction"]["model_weight_N"]
        rows = data["distinct_event_patterns"]
        self.assertEqual(len(rows), 3)
        self.assertEqual(sum(len(x["matrices"]) for x in rows), 6)
        for row in rows:
            e = row["event"]
            got = foot_load(e["right_point_forces_N"], weight)
            self.assertAlmostEqual(got["raw_fraction"], e["right_weight_fraction"])
            self.assertEqual(got["contact"], e["right_contact"])
            self.assertTrue(got["subthreshold_only"])
            self.assertEqual(got["qualified_fraction"], 0)
            self.assertEqual(e["original_rejection"], "contact_disagreement")
            self.assertFalse(got["hardware_clearance"] or got["real_acceptance"])
        self.assertGreater(max(r["event"]["right_sum_N"] for r in rows), 0.05)

    def test_single_point_boundary_and_mixed_manifold(self):
        self.assertFalse(foot_load([0.05] * 4, 2)["contact"])
        got = foot_load([0.0001, 0.05, 0.0501, 1.5], 1)
        self.assertEqual(got["qualifying_points"], 2)
        self.assertAlmostEqual(got["qualified_fraction"], 1.5501)
        self.assertAlmostEqual(got["raw_N"], 1.6002)
        self.assertTrue(got["contact"])
        self.assertFalse(got["subthreshold_only"])

    def test_nonfoot_load_never_disappears(self):
        for other in (0.001, 0.05, 0.1):
            got = floor_loads({1: [1.0], 2: [1.0], 3: [other]}, 1, 2, 2)
            self.assertTrue(got["both_contact"])
            self.assertFalse(got["foot_only"])
        self.assertTrue(
            floor_loads({1: [1.0], 2: [1.0], 3: [0.0]}, 1, 2, 2)["foot_only"]
        )
        self.assertFalse(floor_loads({1: [], 2: [1.0]}, 1, 2, 2)["both_contact"])

    def test_absent_invalid_and_nonfinite_inputs(self):
        for points in (
            None,
            {},
            [True],
            ["0"],
            [-1.0],
            [float("nan")],
            [float("inf")],
            [1e308] * 2,
        ):
            with self.assertRaises(ValueError):
                foot_load(points, 1)
        for weight in (False, 0, -1, float("inf"), float("nan"), 1e-320):
            with self.assertRaises(ValueError):
                foot_load([1.0], weight)
        for data, left, right in [({1: [1]}, 1, 2), ({1: []}, 1, 1)]:
            with self.assertRaises(ValueError):
                floor_loads(data, left, right, 1)
