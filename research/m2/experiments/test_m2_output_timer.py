import tempfile
import unittest
from pathlib import Path

import m2_output_timer as timer
from test_m2_tick_replay import trial


class OutputTimer(unittest.TestCase):
    def test_previous_limit_until_commit(self):
        for delay in [-1, 0, 1, 2**32]:
            t = timer.Timer()
            self.assertTrue(t.commit(7, 100, 200))
            self.assertEqual(t.commit(8, 200 + delay, 300), delay < 0)
            if delay >= 0:
                self.assertEqual(t.stop, 200)
                self.assertFalse(t.commit(9, 201 + delay, 500 + delay))

    def test_invalid_or_missing_ticks(self):
        for n, due in [(3, 200), (1, 200), (2, 125), (2, 20127), (2, True)]:
            t = timer.Timer()
            self.assertTrue(t.commit(1, 100, 200))
            self.assertFalse(t.commit(n, 125, due))
            self.assertFalse(t.commit(2, 126, 200))
        with self.assertRaises(ValueError):
            t.advance(124)

    def test_wrap_and_last_microsecond(self):
        with tempfile.TemporaryDirectory() as td:
            exe = Path(td) / "clock"
            timer.replay.build(exe)
            for base in (100000, 2**32 - 65000):
                rows = [(*r[:4], [r[4:]] if r[5] else []) for r in trial(base)]
                result, events = timer.schedule(exe, base, rows)
                self.assertEqual(result[:3], ("end", 3063, 0))
                self.assertEqual(events[0][2] - base, 30001)
                self.assertEqual(events[5][2] - base, 75000)
                self.assertEqual(events[6][1] - base, 74999)
                self.assertEqual(events[6][2] - base, 95000)

    def test_expiry_between_two_arrivals(self):
        with tempfile.TemporaryDirectory() as td:
            exe = Path(td) / "clock"
            timer.replay.build(exe)
            for first in (74999, 75000):
                rows = [
                    (*r[:4], [r[4:]] if r[5] else [])
                    for r in trial(
                        100000, receive=first, pick=75001, sample=75002, check=75002
                    )
                ]
                rows[6][-1].append((175001, 3, 3005, 160000))
                result, events = timer.schedule(exe, 100000, rows)
                self.assertEqual(result[:3], ("receive", 3006, 6))
                self.assertEqual(events[-1][-1], 175000)
                self.assertEqual(
                    timer.receive_stop(rows, 3006, result[3])[:2],
                    (175001, 3) if first == 74999 else (175000, 2),
                )
                for bad in (56, 59):
                    with self.assertRaises(ValueError):
                        timer.receive_stop(rows, 3006, bad)
