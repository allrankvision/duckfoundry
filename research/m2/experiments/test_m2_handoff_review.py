import tempfile
import unittest
from pathlib import Path

import m2_handoff_review as review


def late_check(first, delta):
    rows = []
    for index in range(64):
        stamp = first + 10000 * (index + 1)
        if index >= 2:
            stamp += 5000
        check = stamp + (5000 if index == 0 else 10001 + delta if index == 1 else 0)
        source = first if not rows else rows[-1][2]
        rows.append(
            (
                stamp,
                stamp,
                stamp,
                check,
                [(stamp, index + 1, 2999 + index, source & 0xFFFFFFFF)],
            )
        )
    return rows


class Handoffs(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        temp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(temp.cleanup)
        cls.exe = Path(temp.name) / "sweep"
        review.replay.build(cls.exe)

    def test_old_local_sample_still_expires_after_late_confirmation(self):
        for first in (100000, 2**32 - 30001):
            for delta in (-1, 0, 1):
                result, events = review.sweep(self.exe, first, late_check(first, delta))
                self.assertEqual(
                    events[0], (3000, first + 15000, first + 20001, first + 30001, 17)
                )
                if delta < 0:
                    self.assertEqual(result[:3], ("end", 3063, 0))
                    self.assertEqual(len(events), 64)
                    self.assertEqual(events[1][2] - events[1][1], 1)
                else:
                    self.assertEqual(result, ("finish", 3001, 4, 62, 62))
                    self.assertEqual(len(events), 1)
