import errno
import socket
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch

import sys

try:
    import msgpack
except ImportError:
    from pip._vendor import msgpack
import m2_terminal_reader as reader
from test_m2_terminal_trace import ARGS, TAG


def packet(seq=106, ordinal=105, tag=TAG, link=8, resets=2, flags=7):
    page = reader.HEADER.pack(b"M2P1", tag, ordinal, 4186, 12)
    page += reader.BODY.pack(
        reader.MAGIC, flags, 0, link, resets, 10, 5005, 20, 1, 46, 12, *([0] * 29)
    )
    return msgpack.packb([1, seq, None, page], use_bin_type=True)


@patch.dict(sys.modules, {"msgpack": msgpack})
class Replay(unittest.TestCase):
    def exchange(self, data, late=False, *, expected=ARGS, words=12):
        client, peer = socket.socketpair()
        now = [0]
        with (
            peer,
            patch("time.monotonic_ns", lambda: now[0]),
            ThreadPoolExecutor(1) as pool,
        ):
            peer.settimeout(1)
            future = pool.submit(
                reader.replay_once, client, deadline_ns=500000000, **expected
            )
            parser = msgpack.Unpacker(raw=False)
            for_request = None
            while for_request is None:
                chunk = peer.recv(256)
                self.assertTrue(chunk)
                parser.feed(chunk)
                for_request = next(parser, None)
            self.assertEqual(
                for_request,
                [
                    0,
                    106,
                    "duck_m2_page",
                    [reader.HEADER.pack(b"M2P1", TAG, 105, 4186, words)],
                ],
            )
            if late:
                now[0] = 500000000
            try:
                peer.sendall(data)
                if len(data) < len(packet()):
                    peer.shutdown(socket.SHUT_WR)
                self.assertEqual(peer.recv(256), b"")
            except OSError as exc:
                # An expired reader can close before the peer finishes writing.
                if not late or exc.errno not in (
                    errno.ENOTCONN,
                    errno.EPIPE,
                    errno.ECONNRESET,
                ):
                    raise
            return future.result()

    def test_repeated(self):
        result = self.exchange(packet(flags=55))
        self.assertTrue(result["adopted"] and result["repeated_zero"])
        self.assertFalse(
            result["request_identity_verified"] or result["physical_release_verified"]
        )

    def test_stale(self):
        for args in (
            dict(seq=105),
            dict(ordinal=104),
            dict(tag=b"Y" * 16),
            dict(link=7),
            dict(resets=3),
        ):
            with self.subTest(args=args), self.assertRaises(ValueError):
                self.exchange(packet(**args))

    def test_truncated(self):
        with self.assertRaises(ConnectionError):
            self.exchange(packet()[:-1])

    def test_late(self):
        with self.assertRaises(TimeoutError):
            self.exchange(packet(), late=True)

    def test_before_send(self):
        for case in ("stamp", "expired", "queued"):
            client, peer = socket.socketpair()
            with peer:
                if case == "queued":
                    peer.sendall(packet())
                args = ARGS | ({"binding": b"old"} if case == "stamp" else {})
                with self.assertRaises(
                    TimeoutError if case == "expired" else ValueError
                ):
                    reader.replay_once(
                        client,
                        deadline_ns=0
                        if case == "expired"
                        else time.monotonic_ns() + 500000000,
                        **args,
                    )
                self.assertEqual(client.fileno(), -1)
