import unittest

import m2_tx_review as tx


class LocalTransmission(unittest.TestCase):
    def test_exclusive_deadline(self):
        event = [(3000, 100, 3899, 10000, 17)]
        self.assertEqual(tx.budget(event, 0)["min_margin_us"], 39)
        self.assertEqual(tx.budget(event, 38)["late"], 0)
        self.assertEqual(tx.budget(event, 39)["late"], 1)
        self.assertFalse(tx.budget(event, 0)["drive_verified"])
        for delay in (-1, True, 1.0):
            with self.assertRaises(ValueError):
                tx.budget(event, delay)
        with self.assertRaises(ValueError):
            tx.budget([(3000, 100, 100, 1000, 17)], 0)

    @unittest.skipUnless(
        (tx.CORE / "zephyrSerial.cpp").exists() and (tx.YAW / "scs_bus.h").exists(),
        "archived UNO Q inputs",
    )
    def test_flush_and_interrupt_disagree(self):
        lines = tx.fixture().splitlines()
        self.assertEqual(lines.pop(), "read,23,56,10")
        self.assertEqual(len(lines), 12)
        for i, line in enumerate(lines):
            mode, writes, count, queries, idle = map(int, line.split(","))
            self.assertEqual(i, mode)
            self.assertEqual(idle, int(mode == 0))
            if mode in (1, 2):
                self.assertEqual((writes, count, queries), (1, 113, 1))
            if mode in (3, 4, 5):
                self.assertEqual(writes, 0)
