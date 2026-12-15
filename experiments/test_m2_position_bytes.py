"""In-memory fixtures for the offline position packet audit."""

import unittest

from m2_boot_survey import IDS
from m2_position_bytes import inspect_position


def frame(target, op, payload):
    body = bytes([target, len(payload) + 2, op]) + bytes(payload)
    return b"\xff\xff" + body + bytes([255 - sum(body) % 256])


def batch(width, ids=IDS):
    payload = [42, width]
    for axis in ids:
        payload.extend([axis] + [0] * width)
    return frame(254, 0x83, payload)


class PositionBytesTests(unittest.TestCase):
    def test_position_only_has_unknown_adjacent_pairs(self):
        for packet in (frame(14, 3, [42, 9, 2]), batch(2)):
            result = inspect_position(packet)
            self.assertEqual(result["address_span"], [42, 43])
            self.assertFalse(result["covers_44_47"])
            self.assertIsNone(result["zero_pairs_44_45"])
            self.assertIsNone(result["zero_pairs_46_47"])

    def test_old_payload_and_optional_prefix(self):
        for packet, axes in (
            (frame(24, 3, [42, 99, 6, 0, 0, 0, 0]), 1),
            (batch(6), 15),
        ):
            result = inspect_position(packet)
            self.assertEqual(result, inspect_position(b"\xff" + packet))
            self.assertEqual(result["address_span"], [42, 47])
            self.assertEqual(result["axes"], axes)
            for key in ("zero_pairs_44_45", "zero_pairs_46_47"):
                self.assertEqual(result[key], axes)
            self.assertFalse(result["delivery_verified"])
            self.assertFalse(result["hardware_clearance"])
            self.assertIsNone(result["effective_current"])

    def test_each_adjacent_pair_is_checked_separately(self):
        a = inspect_position(frame(14, 3, [42, 10, 9, 0, 1, 0, 0]))
        b = inspect_position(frame(14, 3, [42, 10, 9, 0, 0, 1, 0]))
        self.assertEqual([a["zero_pairs_44_45"], a["zero_pairs_46_47"]], [0, 1])
        self.assertEqual([b["zero_pairs_44_45"], b["zero_pairs_46_47"]], [1, 0])

    def test_ambiguous_packets_are_never_position_only(self):
        p = batch(2)
        for bad in (
            p + p,
            p[:-1],
            p[1:],
            b"\xff\xff" + p,
            p[:-1] + bytes([p[-1] ^ 1]),
            frame(14, 3, [40, 1, 0]),
            frame(14, 3, [42, 0, 0, 0]),
            frame(14, 2, [42, 2, 0]),
            frame(254, 3, [42, 1, 2]),
            batch(4),
            batch(2, IDS[:-1]),
            batch(2, IDS[::-1]),
            batch(2, [IDS[0]] * 15),
            bytearray(p),
            None,
        ):
            with self.assertRaises(ValueError):
                inspect_position(bad)
