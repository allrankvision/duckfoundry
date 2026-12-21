import os
import unittest
from itertools import product
from pathlib import Path

import m2_exit_boundary as replay

POLICY = os.environ.get("M2_EXIT_POLICY")
START = (100000, 2**32 - 5000)


@unittest.skipUnless(
    POLICY and replay.DATA.is_dir(), "requires reviewed exit policy and offline skill"
)
class ExitBoundary(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.result = replay.compare(Path(POLICY))

    def test_stage_and_prerequisites(self):
        rows = self.result["base"]["case"]
        self.assertEqual(rows, self.result["candidate"]["case"])
        self.assertEqual(len(rows), 300)
        self.assertEqual(
            {tuple(r[:4]) for r in rows},
            set(product(START, (1, 3, 4, 5, 6), range(10), range(3))),
        )
        for _, stage, event, profile, decision, reason, hard in rows:
            if event == 0:
                self.assertEqual((decision, reason, hard), (0, 0, 0))
            elif event == 8:
                self.assertEqual((decision, reason, hard), (5, 6, 6))
            elif stage < 4:
                self.assertEqual((decision, hard), (5, 10))
            elif profile != 2:
                self.assertEqual((decision, hard), (5, 9))
            else:
                self.assertEqual((decision, hard), (1 if stage == 4 else 2, 0))

    def test_confirmation_check_order(self):
        for name, data in self.result.items():
            expected = (
                [0, 11, 11, 8, 13, 13, 6]
                if name == "candidate"
                else [0, 0, 0, 0, 13, 13, 6]
            )
            self.assertEqual(
                data["final"],
                [
                    [t, i, 5 if cause else 4, cause]
                    for t in START
                    for i, cause in enumerate(expected)
                ],
            )
