"""Archived, synthetic mock-board summaries only."""

import json
import unittest
from pathlib import Path

from m2_hold_evidence import review

FOLDER = Path(__file__).resolve().parents[1] / "datasets" / "hardware"


class HoldTiming(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        data = json.loads((FOLDER / "hold-interruptions-v1.json").read_bytes())
        cls.rows = {(r["scenario"], r["jitter_and_wrap"]): r for r in data["pairs"]}
        cls.r = dict(scenario="steady", **cls.rows["steady", False]["after"])

    def test_comparison(self):
        self.assertEqual(len(self.rows), 24)
        for (scenario, wrap), pair in self.rows.items():
            with self.subTest(scenario=scenario, wrap=wrap):
                before = review(dict(scenario=scenario, **pair["before"]))
                after = review(dict(scenario=scenario, **pair["after"]))
                self.assertTrue(before["timing_errors"])
                self.assertEqual(after["timing_errors"], [])
                self.assertFalse(any(after.values()))

    def test_both_streaks(self):
        for field in ("streak_when_entered_ms", "evidence_at_descent_ms"):
            self.assertTrue(review({**self.r, field: 9999})["timing_errors"])
            self.assertFalse(review({**self.r, field: 10000})["timing_errors"])

    def test_event_order(self):
        for change in (
            {"first_lower_sent_ms": 10041},
            {"owner_change_ms": 10040},
            {"evidence_at_descent_ms": 10041},
            {"first_lower_sent_ms": None},
            {"cancel": "accepted"},
        ):
            self.assertTrue(review({**self.r, **change})["timing_errors"])

    def test_stopped(self):
        for name in ("stale", "cancel"):
            row = dict(scenario=name, **self.rows[name, False]["after"])
            self.assertTrue(review({**row, "descent_ms": 10200})["timing_errors"])
            self.assertTrue(review({**row, "first_lower_sent_ms": 0})["timing_errors"])

    def test_supervised_retry(self):
        row = dict(
            scenario="supervised_loss", **self.rows["supervised_loss", True]["after"]
        )
        self.assertIn(
            "missing_new_confirmation",
            review({**row, "confirm_retry": "none"})["timing_errors"],
        )

    def test_malformed(self):
        for v in (False, -1, 1.0, float("nan"), "10000"):
            with self.assertRaises(ValueError):
                review({**self.r, "first_lower_sent_ms": v})
        with self.assertRaises(ValueError):
            review({**self.r, "result": "unknown"})

    def test_replay_boundaries(self):
        data = json.loads((FOLDER / "passive-arm-v1.json").read_bytes())
        self.assertEqual(data["emulation"]["active_slots"], 16272)
        self.assertTrue(data["emulation"]["matched_phase_timing_and_joint_digest"])
        self.assertEqual(data["forbidden_symbols_found"], 0)
        self.assertFalse(data["stack"]["runtime_stack_proven"])
        for field in ("hardware_clearance", "real_acceptance", "uploaded"):
            self.assertIs(data[field], False)
