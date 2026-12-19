"""Regression tests for M1.5. No device or private recordings required."""

import json
import tempfile
import time
import unittest
from pathlib import Path

from hardware_gate import assess
from hardware_health import SCHEMA, aggregate, interval, normalize, read_sources
from m2_boot_survey import IDS


def frame(n, code=0, **overrides):
    row = {
        "kind": "feedback",
        "epoch": 0,
        "ns": n * 10_000_000,
        "seq": n,
        "sample_us": n * 10000,
        "enabled": True,
        "mask": 32767,
        "imu_ok": True,
        "angles": [0] * 15,
        "targets": [0] * 15,
        "servo_errors": [code] + [0] * 14,
    }
    row.update(overrides)
    return row


class HealthTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def test_active_rising_edge(self):
        rows = [
            frame(1),
            frame(2, 2),
            frame(3, 2),
            frame(4),
            frame(5, 2),
            frame(6, enabled=False),
        ]
        stats, _, events, _ = aggregate({"trial": rows})
        self.assertEqual(stats[0]["powered_bit1"], 2)
        self.assertEqual(stats[0]["coded_us"], 40000)
        self.assertEqual(stats[0]["alarm_frames"], 3)
        self.assertEqual(len(events), 2)
        self.assertEqual(events[1]["context"]["next_off_ms"], 10)
        self.assertIsNone(events[1]["root_cause"])

    def test_unknown_interval_cannot_earn_exposure(self):
        rows = [
            frame(1),
            frame(2, servo_errors=None),
            frame(3, 2),
            frame(4, mask=32766),
            frame(5, 2),
        ]
        stats, _, events, _ = aggregate({"trial": rows})
        self.assertEqual(stats[0]["coded_us"], 0)
        self.assertEqual(stats[1]["coded_us"], 20000)
        self.assertEqual(stats[0]["powered_bit1"], 0)
        self.assertIsNone(events[0]["new_bits"])
        self.assertIsNone(events[0]["context"]["next_code"])

    def test_break_epoch_and_wrap(self):
        for r in [
            frame(3),
            frame(2, epoch=1),
            frame(2, sample_us=85000),
            frame(2, sample_us=9999),
        ]:
            self.assertIsNone(interval(frame(1), r))
        self.assertEqual(
            interval(frame(1, seq=2**32 - 1, sample_us=2**32 - 50), frame(0)), 50
        )

    def test_alarm_at_rise_and_delayed_release(self):
        rows = [
            frame(1, enabled=False),
            frame(2, 2),
            frame(3, enabled=False, sample_us=121000),
        ]
        stats, _, events, _ = aggregate({"trial": rows})
        self.assertEqual(stats[0]["powered_bit1"], 0)
        self.assertEqual(events[0]["context"]["window_frames"], 1)
        self.assertEqual(events[0]["context"]["next_off_ms"], 101)

    def test_deduplicate_or_reject(self):
        a, b = self.root / "one", self.root / "two"
        a.write_text(json.dumps([frame(1), frame(2)]))
        b.write_text(json.dumps([frame(2), frame(3)]))
        sources, _ = read_sources(self.root, ["one", "two"])
        self.assertEqual([s["added"] for s in sources], [2, 1])
        b.write_text(json.dumps([frame(2, 2)]))
        with self.assertRaisesRegex(ValueError, "Conflicting"):
            read_sources(self.root, ["one", "two"])

    def test_bad_payload(self):
        for row in [
            frame(1, angles=[float("nan")] * 15),
            frame(1, servo_errors=[]),
            frame(1, 256),
            frame(1, mask=32768),
        ]:
            with self.assertRaises(ValueError):
                normalize(row)

    def test_gate(self):
        path = self.root / "health.json"
        self.assertTrue(assess(path, "a"))
        doc = {
            "schema": SCHEMA,
            "device": "a",
            "motor_ids": IDS,
            "motors": [{"id": m, "state": "HEALTHY"} for m in IDS],
            "stand_allowed": True,
            "blockers": [],
            "coverage": "archived_only",
        }
        path.write_text(json.dumps(doc))
        self.assertTrue(assess(path, "b"))
        self.assertTrue(assess(path, "a"))
        doc["coverage"] = "current_review"
        self.assertTrue(assess(path, "a"))
        now = time.time()
        doc.update(reviewed_at_s=now - 120, valid_until_s=now - 1)
        path.write_text(json.dumps(doc))
        self.assertTrue(assess(path, "a"))
        doc.update(valid_until_s=now + 60)
        path.write_text(json.dumps(doc))
        self.assertEqual(assess(path, "a"), [])
        for state in ("UNKNOWN", "SUSPECT", "DEGRADED", "FAULT", "invalid"):
            doc["motors"][0]["state"] = state
            path.write_text(json.dumps(doc))
            self.assertTrue(assess(path, "a"))
        doc["motors"].pop()
        path.write_text(json.dumps(doc))
        self.assertTrue(assess(path, "a"))
