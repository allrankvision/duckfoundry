"""Generated diagnostic records only."""

import json
import struct
import unittest
import zlib
from pathlib import Path

from m2_alarm_trace_review import review


def record(n=16, header=2, tail=0, start=99, end=99, site=1, last=1):
    data = bytes((255, 255, 7, n - 4, header))
    if n == 16:
        data += bytes(9) + bytes((tail,))
    data += bytes((~sum(data[2:]) & 255,))
    return struct.pack("<3I4B16s", start, end, 789, n, site, last, site | last, data)


def seal(prefix):
    return bytes(prefix) + struct.pack("<I", zlib.crc32(prefix))


def build(counts, *entries):
    body = struct.pack("<4s7I", b"DQR3", 100, *counts, 0, 0)
    return seal(body + b"".join(x or bytes(32) for x in entries).ljust(128, b"\0"))


class TraceTests(unittest.TestCase):
    def test_idle_is_not_clearance(self):
        s = review(build((0, 0, 0, 0)))
        self.assertFalse(s["first"])
        self.assertIsNone(s["root_cause"])
        self.assertFalse(s["hardware_clearance"] or s["real_acceptance"])

    def test_do_not_add_overlapping_counters(self):
        f = record(header=0, tail=2, site=2, last=2)
        s = record(6)
        r = review(build((2, 1, 1, 1), f, f, s, f))
        self.assertEqual(r["bit1_packets_at_least"], 2)
        self.assertFalse(r["first"]["outside_bit1"]["request_attributed"])
        self.assertIsNone(r["first"]["short_bit1"]["last_byte_bit1"])
        self.assertFalse(any(e["both_in_this_packet"] for e in r["first"].values()))

    def test_split_and_wrap(self):
        f = record(header=3, tail=2, start=0xFFFFFFFF, end=0, site=1, last=4)
        r = review(build((1, 1, 0, 1), f, f, None, f))
        q = r["first"]["flagged"]
        self.assertEqual(q["read_sites"], ["state", "before_goal"])
        self.assertFalse(q["same_state_window"])
        self.assertTrue(q["both_in_this_packet"])

    def test_non_bit1_can_precede_alarm(self):
        f, s = record(header=4), record()
        self.assertFalse(review(build((2, 1, 0, 0), f, s))["first"]["flagged"]["bit1"])

    def test_saturation(self):
        f, s = record(), record(6)
        self.assertTrue(
            review(build((0xFFFFFFFF, 0xFFFFFFFF, 1, 0), f, f, s))["saturated"]
        )

    def test_each_bit_is_checked(self):
        f = record()
        packet = build((1, 1, 0, 0), f, f)
        for i in range(len(packet) * 8):
            bad = bytearray(packet)
            bad[i // 8] ^= 1 << (i % 8)
            with self.assertRaises(ValueError):
                review(bad)

    def test_inner_invariants_with_valid_outer_crc(self):
        f = record()
        packet = build((1, 1, 0, 0), f, f)
        for offset in [
            0,
            32 + 12,
            32 + 13,
            32 + 14,
            32 + 15,
            32 + 16,
            32 + 19,
            32 + 20,
            32 + 31,
            96,
        ]:
            bad = bytearray(packet[:-4])
            bad[offset] ^= 1
            with self.assertRaises(ValueError):
                review(seal(bad))
        for bad in (None, packet[1:], packet + b"x", list(packet)):
            with self.assertRaises(ValueError):
                review(bad)

    def test_witness_consistency(self):
        f, s, x = record(), record(6), record(start=98)
        for bad in (
            build((1, 2, 0, 0), f, f),
            build((1, 1, 0, 1), f, f, None, f),
            build((1, 1, 0, 0), f, s),
            build((1, 1, 0, 0), f, x),
            build((1, 0, 1, 1), s, None, s, None),
            build((1, 0, 0, 0), s),
            build((1, 0, 0, 0), record(header=0)),
            build((1, 1, 0, 0), record(header=4), f),
            build((1, 1, 0, 0), x, x),
            build((1, 0, 0, 1), f, None, None, x),
        ):
            with self.assertRaises(ValueError):
                review(bad)


class ArchiveTests(unittest.TestCase):
    """Conservation checks on published aggregates, not a device replay."""

    def load(self, name):
        path = (
            Path(__file__).resolve().parents[1]
            / "datasets"
            / "hardware"
            / f"{name}-review-v1.json"
        )
        report = json.loads(path.read_text())
        self.assertIs(report["hardware_clearance"], False)
        self.assertIs(report["real_acceptance"], False)
        return report

    def test_reply_groups_and_control_pairs(self):
        report = self.load("late-reply")
        groups = report["groups"]
        self.assertEqual(sum(g["cases"] for g in groups.values()), report["pairs"])
        self.assertEqual(report["checked_dumps"], report["pairs"])
        self.assertEqual(groups["late"]["cases"], 2 * 15 * 2 * 2 * 4)
        self.assertEqual(groups["split"]["cases"], 2 * 3 * (3 * 15 + 5))
        for prefix in ("late", "split", "phase", "wrap", "lost_off"):
            g = groups[prefix]
            self.assertEqual(g["cases"], g["outside_witness"])
            self.assertEqual(g["after"]["sticky"], g["cases"])
            self.assertEqual(g["after"]["goals"], 0)
            self.assertEqual(g["before"]["goals"], g["cases"])
        for prefix in ("existing", "cycle", "stop"):
            g = groups[prefix]
            self.assertEqual(g["cases"], g["unchanged"])
            self.assertEqual(g["before"], g["after"])
        self.assertGreater(groups["lost_off"]["after"]["gain_while_any_on"], 0)

    def test_off_pairs_and_residual_risk(self):
        report = self.load("off-ack")
        for side, total in report["all_cases"].items():
            rows = [g[side] for g in report["cases"].values()]
            for key, n in total.items():
                self.assertEqual(
                    n, (max if key.startswith("max_") else sum)(r[key] for r in rows)
                )
        candidate = report["all_cases"]["candidate"]
        self.assertEqual(candidate["tests"], report["all_cases"]["prior"]["tests"])
        remaining = sum(
            report["cases"][group]["candidate"]["any_energized_at_gain"]
            for group in ("bc+zero+old", "bc+zero+oldall")
        )
        self.assertGreater(remaining, 0)
        self.assertEqual(remaining, candidate["any_energized_at_gain"])
        self.assertEqual(remaining, report["identical_virtual_bus_transcripts"])

    def test_probe_does_not_hide_missing_or_reused_samples(self):
        report = self.load("probe-shadow")
        for view in [
            report["fast"],
            report["slow"],
            report["boundary"],
            report["replay"]["asynchronous"],
        ]:
            c = view["counts"]
            self.assertLessEqual(c["fresh_imu_lt20"], c["timed"] - c["same_imu"])
            self.assertLessEqual(c["fresh_imu_lt20"], c["including_imu_lt20"])
            self.assertLessEqual(c["including_imu_lt20"], c["commit_lt20"])
            self.assertLessEqual(c["commit_lt20"], c["arrival_lt20"])
            self.assertAlmostEqual(
                view["fraction_of_requested"]["fresh_imu_lt20"],
                c["fresh_imu_lt20"] / view["expected_slots"],
            )
        self.assertLess(
            report["boundary"]["counts"]["including_imu_lt20"],
            report["boundary"]["counts"]["including_imu_le20"],
        )

    def test_prefix_windows(self):
        report = self.load("support-prefix")
        for name, views in report["results"].items():
            for group in views["late"].values():
                self.assertEqual(group["total"], 61 * report["counts"][name])
                self.assertEqual(
                    group["passed_windows"], group["passed_good"] + group["passed_bad"]
                )
                self.assertLessEqual(group["passed_good"], group["good_windows"])
        x, y = report["same_encoders"][0]["qualified"]
        self.assertLess(min(x, y), 0.9)
        self.assertGreater(max(x, y), 0.9)
        self.assertEqual(min(report["same_report_nonsole"]), 0)
        self.assertGreater(max(report["same_report_nonsole"]), 0)
