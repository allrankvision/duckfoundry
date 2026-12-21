"""Fabricated timeline only. No controller or device required."""
import unittest

from m2_step_timing import STAGES, StepTiming, instrument


class StepTest(unittest.TestCase):
    def fixture(self):
        s = StepTiming()
        s.cycle = 1
        s.source = 1
        s.times = {k: 100 * i for i, k in enumerate(STAGES)}
        s.dispatch = dict(source=1, sample_us=123, begin=801, end=899)
        return s

    def test_channel_order(self):
        s = self.fixture()
        self.assertEqual(s.report(1, 1, 123, False)["spans_ns"]["infer"], 100)
        with self.assertRaisesRegex(ValueError, "dispatch order"):
            s.report(1, 1, 123, True)
        s.dispatch.update(begin=320, end=390, source=2)
        self.assertEqual(s.report(1, 2, 123, True)["dispatch_ns"]["source"], 2)
        for args in [(1, 2, 123, False), (2, 2, 123, True), (1, 1, 123, True),
                     (1, 2, 124, True)]:
            self.assertRaises(ValueError, s.report, *args)

    def test_partial_reversal_and_wrong_injection(self):
        for key in STAGES:
            s = self.fixture()
            del s.times[key]
            self.assertRaises(ValueError, s.report, 1, 1, 123, False)
        s = self.fixture()
        s.times["submit_request"] = 599
        self.assertRaises(ValueError, s.report, 1, 1, 123, False)
        s = self.fixture()
        s.pause = "submit"
        s.held = [302, 398]
        self.assertRaises(ValueError, s.report, 1, 1, 123, False)

    def test_duplicate_and_drift(self):
        s = StepTiming()
        s.mark("read", 1, 2)
        self.assertRaises(ValueError, s.mark, "read", 1, 2)
        self.assertRaises(ValueError, instrument, "def step(self): pass")
        self.assertRaises(ValueError, StepTiming, "unknown")
