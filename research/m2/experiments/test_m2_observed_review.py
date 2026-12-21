import tempfile
import unittest
from pathlib import Path

import m2_observed_review as review
from test_m2_handoff_review import late_check


class Observed(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.exe = Path(tmp.name) / "watch"
        review.replay.build(cls.exe)

    def test_wrap_and_prior_expiry(self):
        for start in [100000, 2**32 - 30001]:
            for delta in [-1, 0, 1]:
                result, events = review.sweep(self.exe, start, late_check(start, delta))
                self.assertEqual(len(events), 64 if delta < 0 else 1)
                self.assertEqual(result[0], "end" if delta < 0 else "finish")
                self.assertEqual(events[0][4], 1)
                for *_, accepted, expired in events:
                    self.assertFalse(accepted & (1 << 7 | 1 << 8 | 1 << 11))
                    self.assertTrue(expired & (1 << 14))
                    self.assertFalse(accepted & expired)
                    self.assertFalse((accepted | expired) & (7 << 17))
