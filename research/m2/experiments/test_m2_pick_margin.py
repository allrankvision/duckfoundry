"""Check retrospective clock and handoff bounds independently of raw capture."""

import unittest
from types import SimpleNamespace

import m2_pick_margin as m
import numpy as np


class Margin(unittest.TestCase):
    def test_variable_clock_direct_cones(self):
        samples = [10000, 20000, 30200, 40000, 50000]
        sends = [1_100_000, 1_100_000, 19_000_000, 31_000_000, 46_000_000]
        decodes = [14_000_000, 20_400_000, 31_000_000, 41_000_000, 51_000_000]
        for drift in (50, 100):
            lo, hi = m.clocks(samples, sends, decodes, drift)
            for i, stamp in enumerate(samples):
                lower = []
                upper = []
                for x, tx, rx in zip(samples, sends, decodes, strict=True):
                    distances = [
                        (stamp - x) * rate for rate in (1000 - drift, 1000 + drift)
                    ]
                    lower.append(tx - 4000 - 1000 - drift + min(distances))
                    upper.append(rx + 4000 + 1000 + drift + max(distances))
                self.assertEqual((lo[i], hi[i]), (max(lower), min(upper)))

    def test_clock_impossible(self):
        with self.assertRaisesRegex(ValueError, "inconsistent clocks"):
            m.clocks([10, 20], [100, 100000], [101, 100001], 50)

    def test_wrap_and_wrong_epoch(self):
        for s in ([10, 9], [9, 9], [1, 2**32]):
            with self.assertRaisesRegex(ValueError, "anchor order"):
                m.clocks(s, [100, 200], [150, 250], 50)

    def test_equality_is_inconclusive(self):
        for low, high, expected in [
            (-3, 0, "unknown"),
            (0, 4, "unknown"),
            (-5, -2, "late"),
            (3, 8, "early"),
        ]:
            self.assertEqual(m.compare(low, high), expected)
        with self.assertRaises(ValueError):
            m.compare(3, 2)

    def test_start_restarts_across_missing_status(self):
        frames = np.array(
            [
                [10, 100, 0, 0, 0, 10, 4],
                [11, 111, 0, 0, 0, 10, 4],
                [13, 131, 0, 0, 0, 30, 4],
                [14, 140, 0, 0, 0, 10, 4],
            ]
        )
        self.assertEqual(list(m.start_floor(frames, 4)), [97, 107, 127, 137])
        self.assertEqual(list(m.start_floor(frames, 2)), [99, 109, 129, 139])

    def test_bad_period(self):
        frames = np.array([[10, 100, 0, 0, 0, 10, 3], [11, 101, 0, 0, 0, 10, 4]])
        with self.assertRaisesRegex(ValueError, "inconsistent starts"):
            m.start_floor(frames, 5)

    def test_skipped_command_never_refreshes(self):
        a, b, c = [
            (k, 0, 0, 0, 0, status, k)
            for k, status in enumerate(("observed", "skipped", "inferred"))
        ]
        self.assertEqual(m.replacement_pairs([a, b, c]), [(a, c)])

    @staticmethod
    def example():
        words = [0] * 49
        words[4:7] = [2, 1, 6]
        words[22] = 430
        words[25] = 50
        rx = {
            s: (s, s * 100, 0, 0, 0, 100, 40, *([0] * 9), s * 100000)
            for s in (1, 2, 3, 5, 6)
        }
        data = SimpleNamespace(words=words, rx=rx, pauses=[(220000, 240000)])
        return data, [(1, 0, 90, 0, 0, "observed", 1), (2, 3, 300, 0, 0, "observed", 5)]

    def test_old_checked_before_consuming_new(self):
        data, ledger = self.example()
        result = m.periods(data, ledger, 200)
        self.assertEqual(result["initial"]["checked"], 1)
        self.assertEqual(result["sustained"]["checked"], 4)
        self.assertEqual(result["sustained"]["hidden"], [4])
        self.assertEqual(result["sustained"]["max_low_us"], 430)
        self.assertEqual(result["possible_peak_ticks"], [4, 5])
        self.assertEqual(result["gc_offsets_ns"], [[120000, 140000]])

    def test_no_split_within_gap(self):
        data, ledger = self.example()
        with self.assertRaisesRegex(ValueError, "hidden boundary"):
            m.periods(data, ledger, 300)

    def test_unexplained_expiry(self):
        data, ledger = self.example()
        data.words[10] = 1
        with self.assertRaisesRegex(ValueError, "unresolved expiry"):
            m.periods(data, ledger, 200)

    def test_real_held_source_and_peak(self):
        report = m.run("19-p0-rt02")
        self.assertFalse(report["hardware_clearance"])
        self.assertEqual(report["phases"]["possible_peak_ticks"], [3411])
        self.assertEqual(report["phases"]["sustained"]["hidden"], [157155])
        self.assertEqual(len(report["rates"][50]["pressure"]), 1)
        row = report["rates"][50]["pressure"][0]
        self.assertEqual(row["remaining_at_check_us"], [4982, 4982])
        self.assertEqual(row["budget_ns"]["decode"][0], "early")
        self.assertEqual(row["budget_ns"]["submit"][0], "unknown")
