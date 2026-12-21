"""Bounded trace handling with synthetic, independent writer sequences."""

import unittest
from types import SimpleNamespace

from m2_step_timing import STAGES
from m2_step_window import Window


class WindowTests(unittest.TestCase):
    def test_different_rates_and_bad_pair(self):
        window = Window(2)
        window.steps.append((1, 10, *range(11)))
        window.sends.append((3, 10, 1, 2, 3, 5))
        window.sends.append((4, 12, 2, 6, 7, 9))
        frames = [(3, 10, 1, 4), (4, 12, 2, 8)]
        result = window.export(1, frames)
        self.assertEqual(len(result["sends"]), 2)
        self.assertEqual(result["bytes_reserved"], 264)
        for row in ((3, 12, 1, 4), (3, 10, 1, 6), (3, 10, 2, 4)):
            self.assertRaises(ValueError, window.export, 1, [row, frames[1]])
        self.assertRaises(ValueError, window.export, 1, frames[:1])

    def test_overflow_keeps_calls_but_rejects_report(self):
        w = Window(1)
        c = SimpleNamespace(seq=0)
        fb = SimpleNamespace(seq=10, sample_us=1)

        def step(c):
            for stage in STAGES[:-1]:
                w.mark(stage, 1, fb.seq)

        def send(fb, mode, target):
            c.seq += 1
            return c.seq

        wrapped = w.wrap_send(c, send)
        dispatch = w.wrap_dispatch(lambda requested: wrapped(fb, 0, None))
        for i in (1, 2):
            w.wrap_step(step)(c)
            self.assertEqual(dispatch(1), i)
        self.assertEqual((w.steps.lost, w.sends.lost), (1, 1))
        with self.assertRaisesRegex(ValueError, "incomplete packed"):
            w.export(2, [])

    def test_early_return_and_out_of_order(self):
        w = Window(2)
        w.wrap_step(lambda c: w.mark("read", 1, 1))(None)
        with self.assertRaisesRegex(ValueError, "incomplete trace"):
            w.export(1, [])
        w = Window(2)
        w.steps.append((2, 10, *range(11)))
        w.steps.append((4, 11, *range(11, 22)))
        w.sends.append((3, 10, 1, 2, 3, 5))
        with self.assertRaisesRegex(ValueError, "cycle order"):
            w.export(2, [(3, 10, 1, 4)])
