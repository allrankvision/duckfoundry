import json
import struct
import unittest
from types import SimpleNamespace
from unittest.mock import Mock

import m2_socket_trace as trace


def message(cmd, sample, mode=0):
    from pip._vendor import msgpack

    frame = struct.pack("<4sIIIB63x", b"DQC1", cmd, sample, 0, mode)
    return msgpack.packb([2, "duck_command", [frame]])


class SocketTrace(unittest.TestCase):
    def setUp(self):
        self.sent = SimpleNamespace(command=4, sample_us=123, begin=1, end=9)
        self.stop = SimpleNamespace(command=5, begin=10, end=13)
        a, b = message(4, 123), message(5, 0)
        self.rows = [
            [2, 3, len(a), a[:14].hex()],
            [5, 6, len(a) - 14, a[14:].hex()],
            [11, 12, len(b), b.hex()],
        ]

    def decode(self, rows):
        return trace.decode(json.dumps(rows), [self.sent], self.stop)

    def test_partial(self):
        self.assertEqual(self.decode(self.rows)[4], (123, 2, 5, 6))
        sock = Mock()
        sock.send.return_value = 1
        writes = trace.Writes(sock)
        self.assertEqual(writes.send(memoryview(b"ab")), 1)
        self.assertEqual(writes.rows[0][2:], (2, "61"))
        sock.send.side_effect = TimeoutError
        with self.assertRaises(TimeoutError):
            writes.send(memoryview(b"b"))
        self.assertEqual(len(writes.rows), 1)

    def test_missing_duplicate_or_wrong_command(self):
        a, b, c = self.rows
        for rows in (
            [a],
            [a, b],
            [c],
            [a, b, c, [12, 13, *c[2:]]],
            [a, [5, 6, b[2] + 1, b[3]], c],
            [a, [2, 6, *b[2:]], c],
            [a, b, [11, 14, *c[2:]]],
        ):
            with self.assertRaises(ValueError):
                self.decode(rows)
        for bad in (message(4, 124), message(3, 123), message(4, 123, 1)):
            with self.assertRaises(ValueError):
                self.decode([[2, 5, len(bad), bad.hex()], c])
