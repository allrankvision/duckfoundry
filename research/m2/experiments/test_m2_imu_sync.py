"""Offline boundary checks, including coding the same-tick order explicitly."""

import unittest

if __package__:
    from . import m2_imu_sync as sync
else:
    import m2_imu_sync as sync


class Timing(unittest.TestCase):
    def test_poll_branches(self):
        self.assertEqual(
            [
                sync.status_cost(50, k, locked)
                for k, locked in [
                    (1, True),
                    (1, False),
                    (2, False),
                    (25, True),
                    (25, False),
                    (None, False),
                ]
            ],
            [50, 70, 320, 6050, 6070, 6250],
        )
        for k in (0, 26, 1.5):
            with self.assertRaises(ValueError):
                sync.status_cost(50, k)

    def test_slot(self):
        self.assertEqual(
            [sync.skipped(x + 6070) for x in [3929, 3930, 13930]], [0, 1, 2]
        )

    def test_hold(self):
        self.assertTrue(sync.held(500000)["publish_imu_ok"])
        self.assertFalse(sync.held(500001)["publish_imu_ok"])
        self.assertFalse(sync.held(20000)["exceeds_entry_age"])
        self.assertTrue(sync.held(20001)["exceeds_entry_age"])
        self.assertFalse(sync.held(10000, failed=True)["publish_imu_ok"])
        self.assertTrue(sync.held(90000, zeros=9)["publish_imu_ok"])
        self.assertFalse(sync.held(100000, zeros=10)["publish_imu_ok"])

    def test_order(self):
        args = ([100, 200, 300], [30, 175, 250])
        self.assertEqual(sync.replay(*args, publish=15, early=10), [30, 175, 250])
        self.assertEqual(
            sync.replay(*args, publish=15, early=10, publish_first=False), [30, 30, 250]
        )
        self.assertEqual(sync.replay(*args, cost=25), [55, 200, 275])
        self.assertEqual(sync.replay(*args, early=26), [30, 30, 250])

    def test_archive(self):
        r = sync.run()
        self.assertEqual(
            r["baseline"],
            {
                "frames": 2004,
                "repeats": 140,
                "min_age": 75,
                "median_age": 668,
                "max_age": 10952,
            },
        )
        a, b, c = [v["cases"] for v in r["scenarios"].values()]
        self.assertEqual([x["original"]["repeats"] for x in (a, b, c)], [140] * 3)
        self.assertEqual(
            [x["earlier_500"]["repeats"] for x in (a, b, c)], [140, 2, 140]
        )
        self.assertEqual(a["late_publish"], a["earlier_take"])
        self.assertEqual(a["second"]["max_age"], 20302)
        self.assertEqual(r["second_example"][2]["seq"], 10823)
        self.assertEqual(
            a["second"]["repeats"], a["ready_with_publish_and_take"]["repeats"]
        )
        self.assertNotEqual(
            a["second"]["max_age"], a["ready_with_publish_and_take"]["max_age"]
        )


if __name__ == "__main__":
    unittest.main()
