"""Counterexamples are required results. A read match is not a clearance."""
import unittest
import m2_short_readback


class ReadbackTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.stats = m2_short_readback.run()

    def test_coverage(self):
        self.assertEqual(self.stats['axes'], 15)
        self.assertEqual(self.stats['baseline_residual_accepted'], 15)
        self.assertEqual(self.stats['invalid_rejected'], 13 * 15)

    def test_unresolved(self):
        self.assertEqual(self.stats['stale_only_accepted'], 15)
        self.assertEqual(self.stats['late_feedback_dispatch'], 15)

    def test_serial_timing(self):
        self.assertEqual(self.stats['candidate_us'] - self.stats['original_us'], 1300)
        self.assertEqual(self.stats['first_to_last_us'], 27 * 10000)
        self.assertEqual(self.stats['preload_tick_to_last_us'], 28 * 10000 + 1590)
        self.assertEqual(self.stats['sweep_us'], 15 * 1590)
        self.assertGreater(self.stats['sweep_us'], 20000)
        self.assertLess(self.stats['sweep_us'], 75000)


if __name__ == '__main__':
    unittest.main()
