import unittest

import m2_fifo_join as replay


@unittest.skipUnless(
    (replay.tx.CORE / "zephyrSerial.cpp").exists()
    and (replay.tx.YAW / "scs_bus.h").exists(),
    "local yaw01 and Zephyr archive",
)
class JoinedFill(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        rows = [list(map(int, row.split())) for row in replay.run().splitlines()]
        cls.data = {tuple(row[:3]): row[3:] for row in rows}
        assert len(rows) == len(cls.data) == 72

    def test_before_fill(self):
        for wrap in (0, 1):
            for event in (1, 2, 3):
                self.assertEqual(self.data[wrap, 0, event][:2], [113, 1])
                self.assertEqual(self.data[wrap, 1, event], [0, 0, 1])

    def test_after_check_and_after_one_byte(self):
        for wrap in (0, 1):
            for stage in (5, 10):
                for offset in range(5):
                    self.assertEqual(self.data[wrap, 0, stage + offset][0], 113)
                    stopped = int(offset in (1, 4))
                    self.assertEqual(
                        self.data[wrap, 1, stage + offset], [113, 1 - stopped, stopped]
                    )

    def test_wire_floor(self):
        for wrap in (0, 1):
            for link in (0, 1):
                for event in (0, 15):
                    self.assertEqual(self.data[wrap, link, event], [113, 1, 0])
                for event in (4, 16, 17):
                    self.assertEqual(self.data[wrap, link, event], [0, 0, 1])

    def test_submission_identity_and_revoke(self):
        rows = [list(map(int, row.split())) for row in replay.run(identity=True).splitlines()]
        self.assertEqual(len(rows), 42)
        for i, (base, mode, taken, launched, size, writes, stopped) in enumerate(rows):
            with self.subTest(base=base, mode=mode):
                self.assertEqual(base, (0, 2**32 - 70500, 2**33 + 1)[i // 14])
                self.assertEqual(mode, i % 14)
                self.assertEqual(taken, mode not in (1, 8))
                self.assertEqual(launched, mode not in (1, 2, 8))
                # A revoke inside the driver or after one byte cannot recall a frame.
                self.assertEqual(size, 113 if mode in (0, 5, 6) else 0)
                self.assertEqual(writes, mode == 0)
                self.assertEqual(stopped, mode != 0)
