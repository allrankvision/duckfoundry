"""Boundary tests for the serialized no-drive replay candidate."""

import tempfile
import unittest
from pathlib import Path

import m2_tick_replay as replay


def trial(base, receive=74998, pick=74999, sample=74999, check=74999):
    rows = []
    for n in range(1, 65):
        at = base + n * 10000
        if n == 7:
            rows.append(
                (
                    base + 74997,
                    base + pick,
                    base + sample,
                    base + check,
                    base + receive,
                    2,
                    3005,
                    (base + 60000) & 0xFFFFFFFF,
                )
            )
        else:
            # Initial source persists through tick 6. From tick 8, one
            # fresh pulse per tick, using the previous frame's stamp.
            pulse = (
                (at - 1, 1, 2999, base & 0xFFFFFFFF)
                if n == 1
                else (
                    (at - 1, n - 5, 2998 + n, rows[-1][2] & 0xFFFFFFFF)
                    if n > 7
                    else (0, 0, 0, 0)
                )
            )
            rows.append((at, at, at, at, *pulse))
    return rows


class Gate(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.exe = Path(tmp.name) / "gate"
        replay.build(cls.exe)

    def test_prior_expiry_with_fresh_replacement(self):
        for base in (100000, 2**32 - 74999):
            for expected, times in [
                (("end", 3063, 0), (74998, 74999, 74999, 74999)),
                (("receive", 3006, 6), (75000, 75001, 75001, 75002)),
                (("sample", 3006, 6), (74998, 75000, 75000, 75001)),
                (("sample", 3006, 6), (74998, 74999, 75000, 75001)),
                (("finish", 3006, 6), (74998, 74999, 74999, 75000)),
                (("finish", 3006, 6), (74998, 74999, 74999, 75001)),
            ]:
                with self.subTest(base=base, times=times):
                    self.assertEqual(
                        replay.run(self.exe, base, trial(base, *times)), expected
                    )

    def test_truncation_and_impossible_order(self):
        import subprocess

        with self.assertRaises(ValueError):
            replay.run(self.exe, 100000, trial(100000)[:-1])
        with self.assertRaises(subprocess.CalledProcessError):
            replay.run(self.exe, 100000, trial(100000, receive=75000))

    def test_batches_fail_closed_after_overwrite(self):
        base = 100000
        rows = [(*r[:4], [r[4:]] if r[5] else []) for r in trial(base)]
        self.assertEqual(
            replay.run_batches(self.exe, base, rows), ("end", 3063, 0, 0, 0)
        )
        rows[6][-1].append((base + 74999, 3, 3005, base + 60000))
        self.assertEqual(
            replay.run_batches(self.exe, base, rows), ("receive", 3006, 9, 57, 57)
        )
        rows[6][-1].reverse()
        import subprocess

        with self.assertRaises(subprocess.CalledProcessError):
            replay.run_batches(self.exe, base, rows)

    def test_batches_do_not_recover_after_expiry(self):
        base = 100000
        for times in [(74998, 74999, 74999, 75000), (75000, 75001, 75001, 75002)]:
            rows = trial(base, *times)
            batch = [(*r[:4], [r[4:]] if r[5] else []) for r in rows]
            self.assertEqual(
                replay.run_batches(self.exe, base, batch),
                (*replay.run(self.exe, base, rows), 57, 57),
            )

    def test_first_observed_is_not_first_sent(self):
        base = 100000
        rows = [(*r[:4], [r[4:]] if r[5] else []) for r in trial(base)]
        rows[0][-1].clear()
        self.assertEqual(
            replay.run_batches(self.exe, base, rows), ("receive", 3006, 8, 57, 57)
        )
