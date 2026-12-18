"""Offline tests with invented measurements and published aggregate counts."""

import csv
import hashlib
import unittest
from collections import Counter
from pathlib import Path

from m2_hold_events import describe

ROOT = Path(__file__).resolve().parents[1]
DOC = ROOT / "docs/m2"


class Evidence(unittest.TestCase):
    def test_charge15_manifest_is_unchanged(self):
        # Verify the historical record independently of today's firmware.
        # docs/m2/README.md links the snapshot for checking the recorded files.
        manifest = (DOC / "charge15.sha256").read_text(encoding="ascii")
        self.assertEqual(
            hashlib.sha256(manifest.encode("ascii")).hexdigest(),
            "16ef06a503fa1e384864a5741cc7db14f7e3e09d8f4560b70aa759ce13891630",
        )

    def test_counts(self):
        with (DOC / "trials.csv").open() as f:
            trials = list(csv.DictReader(f))
        with (DOC / "cycles.csv").open() as f:
            cycles = list(csv.DictReader(f))
        self.assertEqual((len(trials), len(cycles)), (13, 20))
        self.assertEqual(sum(int(t["frames"]) for t in trials), 70131)
        accepted = Counter(c["trial"] for c in cycles if c["accepted"] == "1")
        self.assertEqual((sum(accepted.values()), max(accepted.values())), (7, 2))
        self.assertEqual(
            {t["trial"]: int(t["completed"]) for t in trials if int(t["completed"])},
            dict(accepted),
        )
        high = [c for c in cycles if c["hold"] == "1"]
        self.assertEqual(len(high), 16)
        self.assertTrue(all(c["controlled_descent"] == "1" for c in high))

    def setUp(self):
        self.rows = [
            {
                "enabled": True,
                "posture_status": 258,
                "seq": i,
                "sample_us": i * 10000,
                "imu_us": i * 10000 - 5000,
                "mask": 32767,
                "watchdog": False,
                "imu_ok": True,
                "servo_errors": [0] * 15,
                "targets": [int(i >= 245)] + [0] * 14,
                "gyro_corrected": [0, 0, 2],
            }
            for i in range(360)
        ]

    def test_burst_before_and_after_cutoff(self):
        for i in (244, 251, 255, 300):
            self.rows[i]["gyro_corrected"] = [0, 3, 0]
        s = describe(self.rows)
        self.assertEqual(
            (s["late_frames"], s["onset_ms"], s["last_ms"]), (3, 2440, 2550)
        )
        self.assertEqual(s["next_target_ms"], 10)
        self.assertIsNone(s["previous_target_ms"])

    def test_threshold_and_clock(self):
        self.assertEqual(describe(self.rows)["late_frames"], 0)
        self.rows[290]["imu_us"] = self.rows[289]["imu_us"]
        with self.assertRaises(ValueError):
            describe(self.rows)
        with self.assertRaises(ValueError):
            describe(self.rows[:289] + self.rows[290:])
