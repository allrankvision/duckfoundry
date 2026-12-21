"""Tests for policy window provenance and timeline reconstruction."""

import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

from m2_policy_window import PERIOD, Window, analyze, counters, delta, instrument_run


class TimingTests(unittest.TestCase):
    def test_thread_self(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self.assertIsNone(counters(8, root))
            (root / "stat").write_text("8 (odd ) name) S " + "0 " * 18 + "123 42")
            (root / "schedstat").write_text("5000 92 7\n")
            self.assertEqual(counters(8, root), [123, 5000, 92, 7])
            self.assertIsNone(counters(9, root))
            for bad in ("", "1 2 3 4", "-1 23 45", "3 a 5"):
                (root / "schedstat").write_text(bad)
                self.assertIsNone(counters(8, root))

    def test_unknown_counters(self):
        first = [100, 70, 1, 1]
        for last in (
            None,
            [101, 80, 3, 2],
            [100, 68, 2, 2],
            [100, 80, 0, 2],
            [100, 80, 2, 1],
        ):
            self.assertIsNone(delta(first, last))
        self.assertIsNone(delta(first, [100, 80, 1, 2])["runqueue_ns"])
        self.assertEqual(
            delta(first, [100, 80, 8, 3]), {"cpu_ns": 10, "runqueue_ns": 7, "slices": 2}
        )

    def test_wrong_thread(self):
        w = Window(1)
        w.worker = threading.Thread(name=threading.current_thread().name)
        w.begin()
        w.enter(0, 0)
        w.leave()
        w.finish()
        with self.assertRaises(ValueError):
            w.record()

    @patch("m2_policy_window.counters", return_value=None)
    def test_bound(self, probe):
        w = Window(1)
        w.worker = threading.current_thread()
        w.begin()
        for _ in range(2):
            w.enter(0, 0)
            w.leave()
        self.assertEqual(probe.call_count, 1)
        w.finish()
        self.assertEqual(len(w.samples), 1)
        with self.assertRaises(ValueError):
            w.record()

    def test_unexpected_build(self):
        with self.assertRaises(ValueError):
            instrument_run(b"class Controller: pass")

    def setUp(self):
        self.record = {
            "tid": 1,
            "pid": 1,
            "samples": [
                [100, 0, 120, 1, 31, 170],
                [100 + PERIOD, 0, 160 + PERIOD, 60, 85, 200 + PERIOD],
            ],
        }
        self.submits = [(1, 10, 165), (2, 50 + PERIOD, 195 + PERIOD)]
        self.locks = [
            ("voice-motion-lease", 110, 111, 131),
            ("policy50", 121, 140, 150),
            ("policy50", 161 + PERIOD, 162 + PERIOD, 190 + PERIOD),
        ]
        self.warms = [(180, 130 + PERIOD)]
        self.result = {"cut": 0, "end": 3 * PERIOD, "missed_whole_run": 0}

    def read(self):
        return analyze(self.record, self.submits, self.locks, self.warms, self.result)

    def test_overlapping_work(self):
        r = self.read()
        self.assertEqual(r["late"], [20, 60])
        self.assertEqual(r["step"], [50, 40])
        self.assertEqual(r["cpu"], [30, 25])
        self.assertEqual(r["entry"], [19, 1])
        self.assertEqual(r["lease_overlap"], [10, 0])
        self.assertEqual(r["warm_late"], [0, 30])

    def test_missed_deadline(self):
        self.record["samples"][1][0] += PERIOD
        with self.assertRaisesRegex(ValueError, "phase"):
            self.read()

    def test_bad_submit(self):
        self.submits[0] = (1, 10, 180)
        with self.assertRaisesRegex(ValueError, "submission"):
            self.read()

    def test_bad_warm(self):
        self.warms[0] = (125, 130 + PERIOD)
        with self.assertRaisesRegex(ValueError, "warm"):
            self.read()


class PhaseTests(unittest.TestCase):
    def phase(self, arrival, submit=13_000_000):
        from m2_policy_window import source_phase

        rx = [(1, 0, 1, 10), (2, 10_000_000, arrival, arrival + 2)]
        locks = [
            ("MainThread", 1, 1, 10),
            ("MainThread", arrival, arrival, arrival + 2),
        ]
        locks.extend(
            ("policy50", a, a, a + 2) for a in (100, 150, 200, submit - 50, submit - 1)
        )
        return source_phase(
            rx,
            [(1, 0, submit)],
            sorted(locks, key=lambda r: r[2]),
            {"cut": 0, "end": 20_000_000},
        )

    def test_phases(self):
        self.assertEqual(self.phase(14_000_000), {"not_locked_by_submit": 1})
        self.assertEqual(self.phase(11_000_000), {"after_sample": 1})
        self.assertEqual(self.phase(14_000_000, 9_000_000), {"under_period": 1})
        self.assertEqual(self.phase(175), {"available_at_sample": 1})

    def test_impossible_overlap(self):
        with self.assertRaisesRegex(ValueError, "inconsistent"):
            self.phase(201)
