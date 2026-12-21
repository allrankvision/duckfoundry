"""Regression checks for the memory-only encoder comparison."""
import unittest

import m2_short_write


class ShortWriteTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.report = m2_short_write.run()

    def test_reference(self):
        self.assertEqual(self.report['ticks'], 1607 * 2)
        self.assertEqual(self.report['axis_pairs'], 1607 * 2 * 15)

    def test_negative_controls(self):
        self.assertEqual(self.report['missing_rejected'], 15 * 4)
        self.assertEqual(self.report['nonzero_mismatches'], 15 * 4 * 255)
        self.assertEqual(self.report['bad_frames_rejected'], (113 + 53) * 9 + 30)

    def test_ideal_serialization_us(self):
        fixed = self.report['read_request_bytes'] + self.report['reply_bytes_modeled']
        self.assertEqual([(goal + fixed) * 10 for goal in self.report['goal_bytes']],
                         [3760, 3160])


if __name__ == '__main__':
    unittest.main()
