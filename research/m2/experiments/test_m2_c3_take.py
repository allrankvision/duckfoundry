"""Offline C3 peer timing, including a full clean-interpreter smoke test."""

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import m2_c3_gate as gate
import m2_c3_take as take
from m2_c3_stream import Mailbox, run
from m2_read_span import TTL


class Peer(unittest.TestCase):
    def test_real_child_keeps_legacy_builder_out(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "isolated"
            run(path, "lite", False, measure=True)
            data = json.loads((path / "run.json").read_bytes())
            events = take.trace.decode((path / "trace.bin").read_bytes())
            report = take.measure(data, events, "lite", False)
            self.assertEqual(len(report["ticks"]), 180)
            self.assertTrue(report["rows"])
            data["takes"].pop(100)
            with self.assertRaisesRegex(ValueError, "incomplete peer clock"):
                take.verify(data, events, "lite", False)

    def test_peer_snapshot(self):
        box = Mailbox()
        with patch("m2_c3_stream.clock", side_effect=[100, 300, 400, 2701]):
            self.assertEqual(box.take(10), (0, 0xFFFFFFFF))
            box.publish(1, 100)
            box.publish(2, 101)
            self.assertEqual(box.take(11), (2, 2))
        self.assertEqual(take.picks(box.arrivals, box.takes), {2: (11, 2701)})

    def test_no_extrapolation(self):
        self.assertEqual(take.picks([(1, 77, 9)], [(23, 8, 0)]), {})

    def test_future_echo(self):
        with self.assertRaisesRegex(ValueError, "echo"):
            take.picks([(1, 77, 9)], [(23, 8, 1)])

    def test_missing_publication(self):
        with self.assertRaisesRegex(ValueError, "arrival order"):
            take.picks([(2, 77, 9)], [(23, 20, 2)])

    def test_latest_and_held(self):
        arrivals = [(1, 77, 5), (2, 99, 9)]
        ticks = [(20, 10, 2), (21, 12, 2), (22, 20, 2)]
        self.assertEqual(take.picks(arrivals, ticks), {2: (20, 10)})
        self.assertEqual(take.picks(arrivals, ticks, 3), {1: (20, 10), 2: (21, 12)})

    def test_delayed_replacement_does_not_mask_old_source(self):
        rows = [{"start": 1}, {"start": TTL}]
        ticks = [(1, 2, 1), (2, TTL, 1), (3, TTL + 1, 2)]
        verdict = take.timeline(rows, ticks, {1: (1, 2), 2: (3, TTL + 1)})
        self.assertEqual(verdict, {"first": 3, "old": [3], "new": []})

    def test_late_arrival_distinct(self):
        verdict = take.timeline([{"start": 1}], [(1, TTL + 1, 1)], {1: (1, TTL + 1)})
        self.assertEqual(verdict, {"first": 1, "old": [], "new": [1]})

    def test_every_clock_required(self):
        with self.assertRaisesRegex(ValueError, "tick order"):
            take.picks([], [(1, 8, 0), (1, 9, 0)])

    def test_gate_needs_a_full_window(self):
        raw = {"ticks": [[1, 100, 0]], "rows": []}
        with self.assertRaisesRegex(ValueError, "truncated"):
            list(gate.cases(raw))
