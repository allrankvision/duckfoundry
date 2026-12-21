import unittest

import m2_fifo_veto as replay


@unittest.skipUnless(
    (replay.tx.CORE / "zephyrSerial.cpp").exists()
    and (replay.tx.YAW / "scs_bus.h").exists(),
    "local yaw01 and Zephyr archive",
)
class FirstFill(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.old, cls.new = [
            {
                row[0]: row[1:]
                for row in (list(map(int, line.split())) for line in text.splitlines())
            }
            for text in replay.run()
        ]

    def test_fit_and_late_interrupt(self):
        self.assertEqual(set(self.new), set(range(18)))
        for i in (0, 1, 10):
            self.assertEqual(self.old[i], self.new[i])
            self.assertEqual(self.new[i][:3], [0, 1, 113])
        # Remaining wire time equal to the minimum is too late.
        for i in (2, 3, 4, 5, 6, 7, 15, 16):
            self.assertEqual(self.old[i][:3], [0, 1, 113])
            self.assertEqual(self.new[i][:5], [1, 0, 0, 0, 1])

    def test_zero_progress_and_waiting(self):
        for i in (8, 14):
            self.assertEqual(self.old[i][0], 2)
            self.assertEqual(self.old[i][3], 257)
            partial = int(i == 14)
            self.assertEqual(self.new[i][:5], [1, 0, partial, 1 + partial, 1])
        for i in (9, 13, 17):
            self.assertEqual(self.old[i][0], 3)
            self.assertEqual(self.new[i][:3], [1, 0, 0])

    def test_expiry_after_gate_is_not_retraction(self):
        for i in (11, 12):
            self.assertEqual(self.old[i][:3], [0, 1, 113])
            self.assertEqual(self.new[i][:3], [4, 0, 113])
