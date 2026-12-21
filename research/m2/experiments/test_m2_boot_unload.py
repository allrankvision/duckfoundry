import unittest

from m2_boot_unload import inspect


def envelopes():
    values = bytearray(b"DQB1" + bytes.fromhex("ff3f00032e0a1f506428340d04521600") * 15)
    headers = bytearray(
        b"DQE1"
        + (3074).to_bytes(4, "little")
        + bytes.fromhex("ff3fff3f00000000000000000000") * 15
    )
    return values, headers


def read(*items):
    return inspect(*({"boot_only": True, "packet": x.hex()} for x in items))


class Unload(unittest.TestCase):
    def test_not_alarm_or_permission(self):
        v, h = envelopes()
        v[4 + 14 * 16 + 11] = 2
        result = read(v, h)
        self.assertEqual(
            result["axes"][10]["unload_conditions"],
            ["voltage", "temperature", "current"],
        )
        self.assertEqual(result["axes"][34]["unload_conditions"], ["magnetic_encoder"])
        self.assertEqual(result["axes"][34]["led_mask"], 4)
        self.assertFalse(
            result["hardware_clearance"] or result["independent_stop_verified"]
        )

    def test_ambiguous(self):
        for packet, offset, bit in [
            (0, 5, 2),
            (0, 6, 1),
            (0, 8, 1),
            (0, 15, 16),
            (0, 19, 1),
            (1, 11, 2),
            (1, 12, 2),
            (1, 14, 2),
            (1, 20, 1),
            (1, 217, 1),
        ]:
            items = envelopes()
            items[packet][offset] ^= bit
            with self.subTest(offset=offset), self.assertRaises(ValueError):
                read(*items)
        v, h = envelopes()
        for a, b in [(h, v), (v, h[:-1]), (v[:-1], h)]:
            with self.assertRaises(ValueError):
                read(a, b)
