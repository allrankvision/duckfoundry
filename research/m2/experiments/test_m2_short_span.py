"""Host-only sensitivity and archive regression."""

import unittest
from unittest.mock import patch

import m2_short_span as span


class SpanTest(unittest.TestCase):
    def test_caches(self):
        result = span.review()
        self.assertEqual((result["files"], result["distinct_payloads"]), (24, 16))
        self.assertEqual(
            result["mode_protection_current_speed_counts"],
            [[4, 308, 0, 0, 105], [4, 308, 308, 0, 135]],
        )
        self.assertFalse(result["hardware_clearance"])

    def test_request_number(self):
        _, capture = next(span.captures())
        digest, key, data = span.snapshot(capture)
        packets = [bytearray.fromhex(p) for p in capture["packets"]]
        packets[0][4] ^= 1
        changed = dict(capture, packets=[p.hex() for p in packets])
        new, key2, data2 = span.snapshot(changed)
        self.assertNotEqual(new, digest)
        self.assertEqual((key, data), (key2, data2))
        with self.assertRaisesRegex(ValueError, "scope"):
            span.snapshot(dict(capture, boot_only=False))
        with (
            patch.object(span, "captures", return_value=[]),
            self.assertRaisesRegex(ValueError, "archive changed"),
        ):
            span.review()

    def test_width_and_deadlines(self):
        replay = span.m2_short_write.run()
        self.assertEqual(
            replay["four"],
            {
                "bytes": 83,
                "cleared": 15 * 2 * 255,
                "residual": 15 * 2 * 255,
                "rejected": 83 * 9 + 15,
                "missed_cases": 30,
            },
        )
        result = span.schedule(replay)
        self.assertEqual(result["events"], 2316)
        self.assertEqual(result["rt02_goal_saving_us"], 0)
        self.assertFalse(result["drive_verified"])
        for size, wire in [("113", 3760), ("83", 3460), ("53", 3160)]:
            row = result["modeled"][size]
            self.assertEqual(row["wire_us"], wire)
            remaining = 3799 - wire
            late = row["late_by_extra_us"]
            self.assertEqual(late[str(remaining - 1)], 0)
            self.assertGreater(late[str(remaining)], 0)


if __name__ == "__main__":
    unittest.main()
