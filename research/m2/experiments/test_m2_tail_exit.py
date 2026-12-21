"""Local simulation inputs only. No board, actuator or host control service."""

import csv
import os
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace as Row

import m2_tail_exit as review

FW = os.getenv("M2_SUPERVISOR_FW")
ROOT = Path(__file__).resolve().parents[1] / "runs/m2-goal-tail-cycle-20261221"


@unittest.skipUnless(
    FW and review.boundary.DATA.is_dir(), "requires pinned offline policy"
)
class ExitTiming(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        temp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(temp.cleanup)
        cls.exe = review.compile_gate(Path(temp.name), Path(FW))

    def trace(self, initial_age, commit=0):
        events = []
        takes = []
        writes = []
        chosen = {}
        for i in range(64):
            now = 100000 + i * 10000
            t = Row(tick=3000 + i, take_us=now)
            takes.append(t)
            events.append(["tick", "0", str(t.tick), "0", str(now + commit)])
            if not i or i >= 6:
                n = len(writes) + 1
                writes.append(
                    Row(
                        seq=n, source_us=now - (initial_age if not i else 5000), event=n
                    )
                )
                chosen[n] = t
        return list(
            review.replay(
                self.exe, {"takes": takes, "writes": writes, "chosen": chosen}, events
            )
        )

    def test_renewal_at_deadline(self):
        normal, silent, lost = self.trace(14999)
        self.assertFalse(normal["trip"])
        self.assertEqual((silent["trip"], silent["age_us"]), (3043, 75000))
        self.assertEqual((lost["trip"], lost["later"]), (3037, 26))
        for initial in [15000, 15001]:
            r = self.trace(initial)[0]
            self.assertEqual((r["trip"], r["blocked"], r["later"]), (3006, 1, 57))

    def test_commit_crosses_deadline(self):
        row = self.trace(24999, 1)[0]
        self.assertEqual((row["trip"], row["age_us"], row["blocked"]), (3005, 75000, 0))


@unittest.skipUnless((ROOT / "observations.csv").is_file(), "requires local tail cycle")
class ReturnPath(unittest.TestCase):
    def test_reject_incomplete_or_changed_callbacks(self):
        folder = ROOT / "149/2-always/1000000-baseline"
        events = [
            r
            for r in csv.reader((folder / "mcu.csv").read_text().splitlines())
            if r[0] == "rx"
        ]
        _, pairs = review.reverse_path(folder, events)
        self.assertEqual(len(pairs), len(events))
        with self.assertRaisesRegex(ValueError, "return count"):
            review.reverse_path(folder, events[:-1])
        events[0][3] = "0"
        with self.assertRaisesRegex(ValueError, "identity"):
            review.reverse_path(folder, events)
