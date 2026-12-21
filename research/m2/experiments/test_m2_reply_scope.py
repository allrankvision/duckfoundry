"""Counterexamples in the unmodified diag01 reply parser."""
import unittest
import m2_reply_scope


class ScopeTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.stats = m2_reply_scope.run()

    def test_state_checks(self):
        self.assertEqual(self.stats['clean_duplicate_health'], 15)
        self.assertEqual(self.stats['status_then_clean_blocked_without_survey_alarm'], 15)

    def test_short_reads(self):
        self.assertEqual(self.stats['same_id_matching_old_goal'], 15)
        self.assertEqual(self.stats['same_id_matching_torque'], 30)
        self.assertEqual(self.stats['historical_cross_matches'], 0)
        self.assertEqual(self.stats['full_pre_enable'], 116)
        self.assertEqual(self.stats['first_enabled_seq'], 2815)

    def test_cache_only(self):
        self.assertEqual(self.stats['synthetic_length_flip_cache'], 240)
        self.assertEqual(self.stats['synthetic_single_echo_cache'], 3840)
        self.assertEqual(self.stats['prep_pose_echo_decodable'], 1)


if __name__ == '__main__':
    unittest.main()
