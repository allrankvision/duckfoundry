"""Synthetic tests for the cached tail split. No bench dependencies."""

import unittest

from m2_stock_window import IDS, MOD, interval, recovery, review
from test_m2_stock_status import status


def event(n):
    # Cross the microsecond counter wrap within the first window.
    sample = (n * 10000 - 35000) % MOD
    return {
        "kind": "feedback",
        "epoch": 2,
        "enabled": False,
        "watchdog": False,
        "mask": 32767,
        "seq": n,
        "command_seq": 10,
        "imu_ok": True,
        "imu_us": (sample - 250) % MOD,
        "sample_us": sample,
        "servo_errors": [0] * 15,
        "angles": [0] * 15,
        "rx_ns": n * 10**7,
        "ns": n * 10**7 + 1234,
        "imu_acc_ms2": [0.0, 0.0, -9.8],
        "imu_gyro_dps": [0.0, 0.0, 0.0],
        "fused_gravity": [0.0, 0.0, -1.0],
    }


def window(lo, hi):
    raw = status()
    raw.update(
        imu_calibration=1,
        deployment="a",
        mcu_seq=hi,
        mcu_command_seq=10,
        bench_imu_us=event(hi)["imu_us"],
        angles=[0] * 15,
        uptime_s=hi * 0.01,
        loop_missed=hi // 10,
        sequence_gaps=0,
        mcu_report_drops=0,
        bad_frames=0,
        mcu_overruns=0,
    )
    raw["mcu_runtime"]["bridge_ready_us"] = 1
    return {
        "raw": raw,
        "setup": {
            "session": "one",
            "motor_ids": list(IDS),
            "events": [event(n) for n in range(lo, hi + 1)],
        },
    }


class TailTest(unittest.TestCase):
    def setUp(self):
        self.args = (window(1, 3), [window(1, 8), window(6, 13)], window(14, 16))

    def test_retain_cross_boundary_echo(self):
        out = review(*self.args)
        self.assertFalse(out["hardware_clearance"])
        self.assertEqual([v["overlap"] for v in out["segments"]], [3, 3])
        self.assertEqual([v["max_echo_us"] for v in out["segments"]], [50000] * 2)
        self.assertEqual(
            out["combined"]["echoes_ge_limit"],
            [{"command_seq": 10, "first": 3, "last": 13, "span_us": 100000}],
        )
        self.assertEqual(out["combined"]["duration_us"], 100000)
        self.assertEqual(out["segments"][1]["counters"]["loop_missed"], 1)

    def test_keep_unexplained_or_overlapping_time(self):
        a, b = event(1), event(2)
        b["rx_ns"] = a["rx_ns"] + 75000000
        for remaining in (828124, -1234):
            a["ns"] = b["rx_ns"] - remaining
            b["ns"] = b["rx_ns"] + 5000
            gap = interval([a, b])["callback_gaps"][0]
            self.assertEqual(gap["after_prior_record_ns"], remaining)
            self.assertEqual(
                gap["prior_callback_to_record_ns"] + remaining, gap["gap_ns"]
            )
            self.assertEqual(gap["sample_delta_us"], 10000)

    def test_reject_missing_or_changed_overlap(self):
        a, windows, b = self.args
        with self.assertRaisesRegex(ValueError, "missing overlap"):
            review(a, [windows[0], window(9, 13)], b)
        windows[1]["setup"]["events"][0]["angles"][0] = 1
        with self.assertRaisesRegex(ValueError, "conflicting overlap"):
            review(*self.args)

    def test_endpoint_identity_and_health(self):
        for patch in [
            {"enabled": True},
            {"mcu_seq": 14},
            {"deployment": "b"},
            {"loop_missed": -1},
        ]:
            a, windows, b = self.args
            probe = window(6, 13)
            probe["raw"].update(patch)
            with self.assertRaises(ValueError):
                review(a, [windows[0], probe], b)
        b["setup"]["session"] = "replacement"
        with self.assertRaisesRegex(ValueError, "changed session"):
            review(a, windows, b)

    def test_duplicate_is_not_another_sample(self):
        a, b = event(2), event(3)
        b["imu_us"] = a["imu_us"]
        self.assertEqual(interval([a, b])["imu_reuse"], 1)
        b["imu_gyro_dps"][1] = 0.1
        with self.assertRaisesRegex(ValueError, "inconsistent IMU"):
            interval([a, b])

    def test_discontinuities_and_invalid_imu(self):
        for patch in [
            {"seq": 10},
            {"epoch": 4},
            {"imu_us": 1000000},
            {"servo_errors": [1] * 15},
            {"sample_us": event(1)["sample_us"]},
            {"command_seq": 9},
            {"ns": 1},
        ]:
            with self.assertRaises(ValueError):
                interval([event(1), {**event(2), **patch}])


class RecoveryTest(unittest.TestCase):
    def setUp(self):
        self.before = window(1, 3)
        self.tail = window(1, 1001)
        self.start = window(1021, 1031)
        self.end = window(1035, 1041)
        for snap in (self.tail, self.start, self.end):
            raw = snap["raw"]
            raw["received"] = raw["mcu_seq"]
            raw["receive_interval_ms"] = {"mean": 10, "p99": 10, "max": 10}
            if snap is not self.tail:
                raw["receive_interval_ms"].update(mean=10.09, max=100)
                for row in snap["setup"]["events"]:
                    row["ns"] += 90000000
                    row["rx_ns"] += 90000000

    def run_review(self):
        return recovery(self.before, [self.tail], self.start, self.end)

    def test_new_maximum_then_retained(self):
        first, last = self.run_review()
        self.assertEqual(
            first["new_peak_in_unarchived_span"],
            {"from_seq": 1001, "to_seq": 1021, "intervals": 20},
        )
        self.assertEqual(first["unarchived_frames"], 19)
        self.assertEqual(first["visible"]["max_callback_gap_ns"], 10000000)
        self.assertEqual([p["counters"]["loop_missed"] for p in (first, last)], [3, 1])
        self.assertIsNone(last["new_peak_in_unarchived_span"])

    def test_visible_peak_and_overlap(self):
        self.start["setup"]["events"] = [
            event(i) for i in range(1000, 1021)
        ] + self.start["setup"]["events"]
        first, _ = self.run_review()
        self.assertIsNone(first["new_peak_in_unarchived_span"])
        self.assertEqual(first["visible"]["max_callback_gap_ns"], 100000000)
        self.start["setup"]["events"][0]["angles"][0] = 1
        with self.assertRaisesRegex(ValueError, "conflicting post"):
            self.run_review()

    def test_bad_rolling_series(self):
        stats = self.start["raw"]["receive_interval_ms"]
        for patch in ({"mean": 10.08}, {"max": 400}, {"p99": 9}):
            with self.subTest(patch=patch), self.assertRaises(ValueError):
                self.start["raw"]["receive_interval_ms"] = stats | patch
                self.run_review()

    def test_unverified_order(self):
        raw = self.end["raw"]
        for patch in (
            {"received": 1040},
            {"loop_missed": 102},
            {"sequence_gaps": 1},
            {"uptime_s": 10.31},
        ):
            with self.subTest(patch=patch), self.assertRaises(ValueError):
                self.end["raw"] = raw | patch
                self.run_review()
