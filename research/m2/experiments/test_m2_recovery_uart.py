"""Pin observable ambiguities as well as the bounded-window improvements."""
import os
from pathlib import Path
import unittest

from m2_recovery_uart import replay
from m2_tx_review import YAW


@unittest.skipUnless(YAW.is_dir() and os.getenv("M2_SUPERVISOR_FW"), "requires parser and adapter")
class RecoveryUART(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        adapter = Path(os.environ["M2_SUPERVISOR_FW"]) / "m2_local_bus.h"
        cls.arms = []
        for bounded in (False, True):
            rows = replay(adapter, bounded=bounded).splitlines()
            arm = {(i, case): fields for i, case, *fields in
                   (map(int, line.split()) for line in rows)}
            assert len(rows) == len(arm) == 221
            cls.arms.append(arm)

    def test_single_old_reply_is_indistinguishable(self):
        for arm in self.arms:
            for i in range(15):
                self.assertEqual(arm[i, 0], arm[i, 1])
                self.assertEqual(arm[i, 0], arm[i, 4])
                self.assertEqual(arm[i, 0][0::3], [1, 1])

    def test_double_replies_and_missing_feedback(self):
        prior, bounded = self.arms
        for i in range(15):
            for case in (2, 3, 5, 6, 7, 8):
                self.assertEqual(prior[i, case][0], int(case not in (6, 8)))
                self.assertEqual(bounded[i, case][0], 0)
            for case in (9, 10):
                self.assertEqual(prior[i, case][0], 1)
                self.assertEqual(bounded[i, case][0], 0)

    def test_simulated_wire_time_and_next_tick(self):
        prior, bounded = self.arms
        for i in range(14):
            self.assertEqual(prior[i, 11], [1, 1690, 4, 0])
            self.assertEqual(prior[i, 12], [1, 18030, 7, 0])
            self.assertEqual(bounded[i, 11], [1, 6090, 4, 0])
            self.assertEqual(bounded[i, 12], [0, 2460, 2, 0])
            self.assertEqual(bounded[i, 13][0], 0)
            self.assertEqual(bounded[i, 14], [1, 6090, 7, 0])
