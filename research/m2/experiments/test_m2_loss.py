"""Boundary checks for the actual pinned host and compiled offline probe.

Run against the reviewed controller worktree by supplying M2_EXIT_POLICY.
No device calls and no fallback to a different policy.
"""

import os
import tempfile
import unittest
from pathlib import Path

import verify_m2_loss as loss

POLICY = os.environ.get("M2_EXIT_POLICY")


@unittest.skipUnless(
    POLICY and loss.joint.ARCHIVE.is_dir(), "needs rt02 archive and M2_EXIT_POLICY"
)
class LossTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        work = tempfile.TemporaryDirectory()
        cls.addClassCleanup(work.cleanup)
        records = loss.check(Path(POLICY), Path(work.name) / "loss")
        cls.table = dict(zip(loss.generate(), records, strict=True))

    def test_even_and_odd_bursts(self):
        for start in (10, 11):
            for width in range(11):
                row = self.table[loss.Case("lost_rx", start, width)]
                self.assertEqual(row["gaps"], width)
                self.assertEqual(
                    row["max_old_us"], 30050 + 10000 * max(0, width - (start - 10))
                )
                self.assertEqual(row["old_expired"] > 0, width >= 5 + (start - 10))
        row = self.table[loss.Case("lost_rx", 10, 5)]
        self.assertEqual((row["old_age_us"], row["new_age_us"]), (80050, 10050))
        self.assertEqual(row["pol_at"] - row["timer_at"], 5050)

    def test_replacement_before_deadline_and_commit_race(self):
        for dt in (4999, 5000, 5001):
            r = self.table[loss.Case("lost_rx", 10, 4, dt, 0)]
            self.assertEqual(r["max_old_us"], 70000 + dt)
            self.assertEqual(r["bits"], 4 if dt >= 5000 else 0)
        r = self.table[loss.Case("lost_rx", 10, 5, 4999, 1)]
        self.assertEqual((r["pol_age"], r["pol_action"]), (75000, 5))
        check_us = loss.START + (r["first_tick"] - loss.FIRST) * loss.PERIOD + 4999
        self.assertEqual(check_us - r["pol_at"], 9999)

    def test_complete_stream_can_expire_or_overwrite(self):
        r = self.table[loss.Case("stall_rx", 10, 5)]
        self.assertEqual((r["gaps"], r["first_bits"], r["new_age_us"]), (0, 4, 60050))
        r = self.table[loss.Case("stall_tx", 10, 4)]
        self.assertEqual((r["unmatched"], r["overwritten"], r["bits"]), (0, 1, 256))
        self.assertEqual(self.table[loss.Case("lost_tx", 10, 1)]["bits"], 256)

    def test_host_age_is_not_mcu_age(self):
        for delay in (74999, 75000, 75001):
            quiet = self.table[loss.Case("quiet_pause", 10, delay)]
            self.assertEqual(quiet["bad_incoming"], int(delay == 74999))
            busy = self.table[loss.Case("host_pause", 10, delay)]
            self.assertLess(busy["host_age_ns"], 10_000_000)
            self.assertEqual(busy["pol_reason"], 3)

    def test_no_reauthorization_after_bad_input(self):
        self.assertEqual(len(self.table), 146)
        failures = [r for r in self.table.values() if r["bits"]]
        self.assertEqual(len(failures), 89)
        self.assertEqual(sum(r["bits"] == 256 for r in failures), 4)
        self.assertEqual(sum(r["later"] for r in failures), 1965)
        for row in failures:
            self.assertIn(row["default_hard"], (3, 9))
            self.assertNotEqual(row["pol_action"], 0)
            self.assertGreater(row["later"], 0)
