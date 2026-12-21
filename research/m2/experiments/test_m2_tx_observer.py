import unittest

from m2_tx_observer import replay
from m2_tx_trip import YAW


class Observer(unittest.TestCase):
    @unittest.skipUnless((YAW / "measured_seat_session.h").exists(), "archived yaw01")
    def test_frozen_paths_and_late_observer(self):
        rows = list(replay())
        self.assertEqual(len(rows), 106)
        self.assertEqual(len({r["run"] for r in rows}), 106)
        self.assertEqual(
            {
                (r["site"], r["missing"], r["joint_index"])
                for r in rows
                if r["missing"] and not r["delay_us"]
            },
            {(i, j, k) for i in (1, 2) for j in (1, 2, 3) for k in range(15)},
        )
        timed = [r for r in rows if r["delay_us"]]
        self.assertEqual(
            {(r["delay_us"], r["site"]) for r in timed},
            {(d, i) for d in [75000, 105000] for i in range(1, 6)},
        )
        for r in rows:
            self.assertEqual(r["stage"], r["site"] or 7)
            self.assertEqual(
                r["reason"], 51 if r["missing"] else 57 if r["short"] else 0
            )
            self.assertEqual(r["mask"], [0, 32, 512, 544][r["missing"]])
            self.assertFalse(
                r["physical_release_verified"]
                or r["independent_stop_verified"]
                or r["hardware_clearance"]
            )
        for r in timed:
            self.assertLess(r["entered_us"], 75000)
            self.assertGreaterEqual(r["observed_us"], r["delay_us"])
            self.assertEqual(r["fault"], "expired")
