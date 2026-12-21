import unittest
from itertools import product

import m2_fault_latch as latch


@unittest.skipUnless(latch.BASE.is_dir(), "needs archived session")
class Latch(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.result = latch.compare()

    def test_coverage(self):
        keys = set(
            product((1, 2), (0, 0xFFFF0000), (7, 1, 2, 3, 4), range(5), range(3))
        )
        for batch in self.result.values():
            self.assertEqual(len(batch), 304)
            self.assertEqual({tuple(r[1:6]) for r in batch if r[0] == "fault"}, keys)

    def test_fault_retained(self):
        for row in self.result["sticky"]:
            if row[0] == "fault":
                self.assertEqual(row[6:], [0, 0, 0, 3 if row[3] == 7 else 10])

    def test_requires_a_stream(self):
        for row in self.result["stock"]:
            if row[0] == "fault":
                _, _, _, phase, action, gap, cleared, prep, writes, _ = row
                self.assertEqual(cleared, action >= 2)
                self.assertEqual(prep, cleared and phase == 7)
                self.assertEqual(writes, [0, 7, 6][gap] if prep else 0)

    def test_clean_exit_keeps_original_entry_limit(self):
        normal = [r for r in self.result["stock"] if r[0] == "normal"]
        self.assertEqual(normal, [r for r in self.result["sticky"] if r[0] == "normal"])
        for row in normal:
            self.assertEqual(row[3:], [3235, 1, 4, 23, 241, 20, -25])


@unittest.skipUnless(latch.BASE.is_dir(), "needs archived session")
class Renewal(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.batch = latch.compare(renewal=True)

    def test_cross_product_and_fresh_control(self):
        keys = set(product((1, 2), (0, 0xFFFF0000), (7, 1, 2, 3, 4), range(10)))
        for rows in self.batch.values():
            self.assertEqual(len(rows), 200)
            self.assertEqual({tuple(row[1:5]) for row in rows}, keys)
            for _, _, _, phase, action, *result in rows:
                if action == 0:
                    self.assertEqual(
                        result, [0, 0, 1, int(phase != 7), int(phase != 7)]
                    )

    def test_first_fault_survives_restore_and_new_stream(self):
        reasons = [0, 10, 10, 9, 9, 12, 12, 10, 10, 10]
        for row in self.batch["guarded"]:
            action = row[4]
            if action:
                self.assertEqual(row[5:], [1, reasons[action], 0, 0, 0], row)

    def test_archive_accepts_replacement_at_expiry_and_bad_lineage(self):
        for row in self.batch["stock"]:
            if row[4] in (1, 2, 3, 5, 6):
                self.assertEqual(row[5:9], [0, 0, 1, int(row[3] != 7)], row)
            elif row[4] in (4, 7):
                self.assertEqual(row[5:9], [1, 9 if row[4] == 4 else 10, 0, 0])
