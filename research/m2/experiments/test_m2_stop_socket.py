"""No Bridge import or sockets required."""

import struct
import unittest

from m2_stop_socket_review import measure
from pip._vendor import msgpack


def fixture():
    def frame(cmd, sample):
        raw = struct.pack(
            "<4sIIIBBH15f", b"DQC1", cmd, sample, 0, 0, 0, 0, *([0.0] * 15)
        )
        packet = msgpack.packb([2, "duck_command", [raw]], use_bin_type=True)
        return raw.hex(), packet

    a, x = frame(1, 30000000)
    b, y = frame(2, 0)
    return {
        "candidate": True,
        "site": "partial",
        "ms": 0,
        "marks": {
            "pause": 5,
            "request": 6,
            "signal": 7,
            "hold": 8,
            "resume": 10,
            "attempt": 14,
            "acquired": 15,
            "returned": 20,
        },
        "writes": [
            [1, 4, len(x), x[:8].hex()],
            [11, 13, len(x) - 8, x[8:].hex()],
            [16, 19, len(y), y.hex()],
        ],
        "peer": [[15, a], [18, b]],
        "seq": 2,
    }


class SocketStop(unittest.TestCase):
    def test_split_and_peer_decode_before_stop_return(self):
        r = measure(fixture())
        self.assertEqual((r["before_lock_ns"], r["lock_ns"], r["peer_ns"]), (8, 1, 12))
        self.assertFalse(r["peer_after_return"])
        self.assertFalse(r["hardware_clearance"])

    def test_different_peer_bytes(self):
        r = fixture()
        r["peer"][1][1] = r["peer"][0][1]
        with self.assertRaises(ValueError):
            measure(r)

    def test_no_overlap_or_phantom_cancellation(self):
        for field, value in (
            ("attempt", 12),
            ("signal", 4),
            ("resume", 12),
            ("returned", 18),
        ):
            r = fixture()
            r["marks"][field] = value
            with self.assertRaises(ValueError):
                measure(r)
        r = fixture()
        r["site"] = "entry"
        with self.assertRaises(ValueError):
            measure(r)

    def test_truncated_frame(self):
        r = fixture()
        r["writes"][1][3] = r["writes"][1][3][:-2]
        with self.assertRaises(ValueError):
            measure(r)
