"""MCU-only ordering, independently generated slot writes and clock alignments."""

import random
import unittest
from pathlib import Path

import m2_stock_slot as slot
from test_m2_stock_window import event

MOD = slot.MOD


class SlotBounds(unittest.TestCase):
    def test_randomized_take_and_slot_times(self):
        rng = random.Random(4968)
        rows, changes = [], []
        sample, prior_take, cmd = -5000000, -5010000, MOD - 100
        for i in range(2000):
            take = sample + rng.randrange(1, 8900)
            sample += rng.randrange(9000, 11000)
            if i >= 2 and rng.random() < 0.4:
                cmd = (cmd + 1) % MOD
                write = rng.randint(prior_take + 1, take)
                changes.append((cmd, write, take))
            row = event(i + 1)
            row.update(
                seq=(i - 200) % MOD,
                command_seq=cmd,
                sample_us=sample % MOD,
                imu_us=(sample - 250) % MOD,
            )
            rows.append(row)
            prior_take = take
        gaps = slot.intervals(rows)
        self.assertEqual(len(gaps), len(changes) - 1)
        for gap, a, b in zip(gaps, changes[:-1], changes[1:], strict=True):
            self.assertEqual(gap["commands"], [a[0], b[0]])
            for k, label in enumerate(("slot_write_gap_us", "take_gap_us"), 1):
                lo, hi = gap[label]
                self.assertLessEqual(lo, b[k] - a[k])
                self.assertGreaterEqual(hi, b[k] - a[k])

    def test_discontinuity_and_left_censoring(self):
        data = [event(i + 1) for i in range(5)]
        for i, r in enumerate(data):
            r["command_seq"] = i
        self.assertEqual(
            [g["commands"] for g in slot.intervals(data)], [[2, 3], [3, 4]]
        )
        with self.assertRaises(ValueError):
            slot.intervals(data[:2] + data[3:])
        data[3]["command_seq"] = 0
        with self.assertRaises(ValueError):
            slot.intervals(data)

    def test_diagnostic_crosses_wrap(self):
        rows = [event(i) for i in range(1, 24)]
        for i, r in enumerate(rows):
            r["command_seq"] = 10 + (i >= 3) + (i >= 6) + (i >= 21)
        diag = {
            "disarm_seq": 11,
            "disarm_source_to_rx_us": 15000,
            "disarm_rx_to_read_us": 500,
        }
        self.assertEqual(slot.anchor_candidates(rows, diag), [(1, 0)])
        gap = slot.intervals(rows)[1]
        self.assertEqual(gap["commands"], [12, 13])
        rows[8]["ns"] += 80000000
        for r in rows[9:]:
            r["ns"] += 80000000
            r["rx_ns"] += 80000000
        report = slot.overlap(rows, gap, diag, 0)
        self.assertEqual(report["compatible_sources"], [2])
        self.assertEqual(report["callback_to_record_overlap_floor_us"], [[9, 79997]])
        # An ambiguous endpoint must retain both candidate source frames.
        diag["disarm_rx_to_read_us"] = 5000
        self.assertEqual([i for i, _ in slot.anchor_candidates(rows, diag)], [0, 1])
        diag["disarm_rx_to_read_us"] = 30000
        with self.assertRaisesRegex(ValueError, "no compatible"):
            slot.overlap(rows, gap, diag, 0)

    def test_local_archive(self):
        runs = Path(__file__).resolve().parents[1] / "runs"
        root = runs / "m2-goal-p0return-20261220/stock/baseline"
        sources = runs / "m2-goal-p0slot-20261221/source"
        if not root.exists() or not sources.exists():
            self.skipTest("requires stock recording and matching sources")
        report = slot.analyze(root, sources)
        self.assertFalse(report["hardware_clearance"] or report["dispatch_times_known"])
        self.assertEqual(report["bounded_pairs"], 983)
        (hit,) = report["possible_ge_75000_us"]
        self.assertEqual(hit["slot_write_gap_us"], [349999, 389969])
        self.assertEqual(hit["take_gap_us"], [359994, 379849])
        a, b = report["conditional_overlap"]
        self.assertEqual(a["compatible_sources"], [10769])
        self.assertEqual(
            a["callback_to_record_overlap_floor_us"], [[10784, 140090], [10785, 180567]]
        )
        self.assertEqual(
            b["callback_to_record_overlap_floor_us"], [[10784, 135488], [10785, 138662]]
        )
