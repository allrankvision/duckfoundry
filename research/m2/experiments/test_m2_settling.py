import unittest

import m2_settling as s


class Settle(unittest.TestCase):
    def test_invalid(self):
        self.assertRaises(ValueError, s.counts, [0.5], 1, 1)
        self.assertRaises(ValueError, s.counts, [True], 1, 1)
        self.assertRaises(ValueError, s.summarize, [], 0, 0)
        self.assertRaises(ValueError, s.sample, {"mask": 0})

    @unittest.skipUnless(
        s.ROOT.exists() and s.BASE.exists(), "requires historical onboard logs"
    )
    def test_recorded(self):
        rows = s.run()
        self.assertEqual(
            [(r["name"], r["cycle"]) for r in rows],
            [
                ("diag01", 1),
                ("diag02", 1),
                ("yaw01", 1),
                ("yaw02", 1),
                ("yaw02", 2),
                ("yaw02", 3),
            ],
        )
        self.assertEqual([r["fixed_error"] for r in rows], [56, 56, 57, 58, 59, 59])
        self.assertEqual([r["span_700ms"] for r in rows], [1, 0, 0, 0, 0, 0])
        self.assertEqual([r["largest_change"] for r in rows], [-38, -5, -6, -5, -6, -6])
        for r in rows:
            self.assertEqual(r["fixed_id"], 22)
            self.assertEqual((r["raw"], r["archive"], r["disagree"]), (4, 4, 0))
            self.assertFalse(r["hardware_clearance"])
            self.assertGreaterEqual(
                min(r["exit_elapsed_us"], r["exit_imu_elapsed_us"]), 3000000
            )
            self.assertGreaterEqual(r["first_settled_us"], 700000)
        self.assertEqual(
            [
                (
                    r["next_on"]["seq"],
                    r["next_on"]["goal_error"],
                    r["next_on"]["drift_since_settling"],
                )
                for r in rows
                if r["next_on"]
            ],
            [(6831, 0, 0), (10853, 0, 0)],
        )
