"""M2P1 host tests with synthetic clocks, no transport or device."""

import struct
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import m2_capture_reader as binding
import m2_host_timing as host
from test_m2_capture import Endpoint, sample, words


class Server(Endpoint):
    def __init__(self):
        super().__init__()
        self.packets = []
        self.fault = lambda index, arg, response: response

    def full(self):
        _, rt = sample()
        w = [0x4D325731, 96, 18, 192, 96, 96, 0, 0]
        for i in range(96):
            w.extend([3001 + i, 0x10101, 0, i, i] + [0] * 13)
        rt[11:23] = [0, 96, 96, 96, 0, 0, 0, 96, 0, 0, 0, 0]
        rt[78:82] = [0] * 4
        for i in range(4):
            rt[126 + 4 * i : 130 + 4 * i] = [3001 + i, 0x1010101, 0xFFFFFFFF, 0]
        self.bound[9] = 96
        self.counters = dict(enumerate(rt + w + words(64), 135))

    def call(self, route, arg, timeout):
        if route != "duck_m2_page":
            return super().call(route, arg, timeout)
        assert not self.c.lock._is_owned()
        assert 0 < timeout <= 0.2
        assert type(arg) is bytes
        magic, tag, ordinal, index, n = struct.unpack("<4s16sIII", arg)
        assert magic == b"M2P1" and tag == struct.pack("<4I", *self.bound[1:5])
        assert ordinal == len(self.packets) + 1
        assert 1 <= n <= 40
        self.packets.append((index, n))
        source = [
            self.counters[i] if i < 3239 else self.bound[i - 3239]
            for i in range(index, index + n)
        ]
        body = struct.pack(f"<{n}I", *source).ljust(160, b"\0")
        return self.fault(ordinal, arg, arg + body)


class PageTests(unittest.TestCase):
    def test_exact_equivalence_and_joint_export(self):
        for full in (False, True):
            a, b = Server(), Server()
            with patch.object(
                binding.uuid, "uuid4", return_value=binding.uuid.UUID(int=123)
            ):
                b.boot = a.boot
                scalar, paged = a.start(), b.start()
            if full:
                a.full()
                b.full()
            else:
                a.publish(scalar)
                b.publish(paged)
            trace = {}
            expected = scalar.collect()
            result = paged.collect(paged=True, trace=trace)
            self.assertEqual(expected, result)
            self.assertFalse(result["capture"]["eligible_for_acceptance"])
            self.assertFalse(b.reads)
            self.assertEqual(
                [i for start, n in b.packets for i in range(start, start + n)], a.reads
            )
            self.assertEqual(b.packets[-2:], [(3239, 14), (3239, 1)])
            self.assertEqual(len(trace["checks"]), 2 * len(b.packets) + 1)
            self.assertEqual(
                [r["page"] for r in trace["checks"] if "page" in r],
                list(range(1, len(b.packets) + 1)),
            )
            if full:
                self.assertEqual((len(a.reads), len(b.packets)), (6237, 163))
            else:
                with tempfile.TemporaryDirectory() as folder:
                    receipt = paged.export(Path(folder) / "host")
                    self.assertEqual(len(receipt["join"]["matched"]), 2)
                    self.assertFalse(receipt["join"]["eligible_for_acceptance"])

    def reject(self, cap, board, exc):
        trace = {}
        with self.assertRaises(exc):
            cap.collect(paged=True, trace=trace)
        self.assertTrue(trace["failure"])
        self.assertFalse(board.reads)
        with self.assertRaisesRegex(ValueError, "missing paired"):
            cap.export(None)
        with self.assertRaisesRegex(ValueError, "spent"):
            cap.collect()

    def test_response_corruption_and_noncanonical_types(self):
        for corrupt in [
            lambda x: x[:-1],
            lambda x: x + b"x",
            list,
            bytearray,
            lambda _: None,
            lambda _: bytes(192),
        ]:
            b = Server()
            cap = b.start()
            b.fault = lambda _k, _arg, p, fn=corrupt: fn(p)
            self.reject(cap, b, ValueError)
        for i in [0, 3, 4, 19, 20, 23, 24, 27, 28, 31, 32, 87, 88, 191]:
            with self.subTest(byte=i):
                b = Server()
                cap = b.start()
                b.fault = lambda _k, _arg, p, j=i: (
                    p[:j] + bytes([p[j] ^ 1]) + p[j + 1 :]
                )
                self.reject(cap, b, ValueError)

    def test_partial_or_changed_read_never_reused(self):
        for bad in range(1, 164):
            with self.subTest(page=bad):
                b = Server()
                cap = b.start()
                b.full()

                def changed(k, _arg, p, at=bad):
                    return p[:32] + bytes([p[32] ^ 1]) + p[33:] if k == at else p

                b.fault = changed
                self.reject(cap, b, ValueError)

    def test_prior_pass_replay(self):
        b = Server()
        cap = b.start()
        seen = {}

        def replay(_k, arg, p):
            return seen.setdefault(arg[24:], p)

        b.fault = replay
        self.reject(cap, b, ValueError)

    def test_reject_after_last_page_even_with_matching_echo(self):
        for problem in (
            "restart",
            "epoch",
            "session",
            "stop",
            "enabled",
            "arming",
            "stale",
            "future",
            "reversed",
            "unloaded",
            "rpc",
            "late",
        ):
            b = Server()
            cap = b.start()
            b.full()

            def end(k, _arg, p, reason=problem, board=b):
                if k == 163:
                    c = board.c
                    if reason == "restart":
                        board.boot = str(binding.uuid.uuid4())
                    if reason == "epoch":
                        c.trace_epoch += 1
                    if reason == "session":
                        c.bridge = object()
                    if reason == "stop":
                        c.stop_event.set()
                    if reason == "enabled":
                        c.feedback.enabled = True
                    if reason == "arming":
                        c.arm_pending = True
                    if reason == "stale":
                        board.at = 0.075
                    if reason == "future":
                        c.rx_time = 0.001
                    if reason == "reversed":
                        c.feedback.seq -= 1
                    if reason == "unloaded":
                        c.mode = "off"
                    if reason == "rpc":
                        raise ConnectionError("last response unavailable")
                    if reason == "late":
                        board.at = c.rx_time = 0.200
                return p

            b.fault = end
            with self.subTest(problem=problem):
                self.reject(
                    cap, b, (ValueError, RuntimeError, TimeoutError, ConnectionError)
                )
                self.assertEqual(len(b.packets), 163)

    def test_one_deadline(self):
        for total in (14.999999, 15.0, 15.000001):
            b = Server()
            cap = b.start()
            b.full()

            def advance(k, _arg, p, duration=total, board=b, capture=cap):
                # Each page takes about 92 ms. Supply two real publication
                # events so the deadline test does not first lose freshness.
                for step in (k - 0.5, k):
                    board.at = board.c.rx_time = duration * step / 163
                    ns = round(board.at * 1e9)
                    capture.trace.ns = lambda stamp=ns: stamp
                    with capture.trace.visit(board.c, host.RX, ns) as mark:
                        mark.point = mark.begin = mark.end = ns
                        mark.outcome = host.PUBLISHED
                return p

            b.fault = advance
            if total < 15:
                self.assertEqual(cap.collect(paged=True)["capture"]["observed"], 96)
            else:
                self.reject(cap, b, TimeoutError)
            self.assertEqual(len(b.packets), 163)

    def test_no_unbound_bulk_reads(self):
        e = Server()
        with self.assertRaisesRegex(ValueError, "requires capture"):
            binding.window.collect_idle(e.c, lambda: 0.0, paged=True, with_consume=True)
        self.assertFalse(e.packets)
