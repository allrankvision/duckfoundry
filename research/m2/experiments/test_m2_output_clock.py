import unittest

from m2_output_clock import alternatives, bounds, events
from m2_settling import ROOT


class OutputClock(unittest.TestCase):
    def test_rollover_and_bad_pair(self):
        common = {
            "epoch": 1,
            "enabled": True,
            "imu_ok": True,
            "watchdog": False,
            "posture_status": 258,
        }
        prev = {**common, "seq": 1, "sample_us": 2**32 - 9000, "imu_us": 2**32 - 10000}
        row = {**common, "seq": 2, "sample_us": 1000, "imu_us": 2**32 - 9500}
        event = {
            "decision_seq": 2,
            "imu_to_flush_us": 12000,
            "previous_flush_to_imu_us": -2000,
        }
        self.assertEqual(
            bounds(prev, row, event)["compute_start_gap_bounds_us"], [8500, 11500]
        )
        for change in (
            {"epoch": 2},
            {"seq": 3},
            {"watchdog": True},
            {"enabled": False},
            {"sample_us": 10000},
        ):
            with self.assertRaises(ValueError):
                bounds(prev, {**row, **change}, event)
        with self.assertRaises(ValueError):
            bounds(prev, row, {**event, "previous_flush_to_imu_us": 3000})

    @unittest.skipUnless((ROOT / "evidence.sha256").exists(), "requires onboard events")
    def test_aggregate_does_not_identify_compute(self):
        pairs = {(e["trial"], e["seq"]): e for e in events()}
        self.assertEqual(len(pairs), 7)
        self.assertEqual(
            pairs["yaw02", 8453]["compute_start_gap_bounds_us"], [8182, 11812]
        )
        costs = {k: [] for k in pairs}
        for name, seq, times in alternatives():
            self.assertEqual(times, sorted(times))
            self.assertEqual(times[-1], pairs[name, seq]["sample_to_flush_us"])
            costs[name, seq].append(times[1] - times[0])
        self.assertTrue(all(x == [100, 400] for x in costs.values()))
