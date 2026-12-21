"""Synthetic endpoint tests. Never open a bridge, port or robot connection."""

import hashlib
import struct
import tempfile
import threading
import unittest
import uuid
from pathlib import Path
from types import SimpleNamespace as NS
from unittest.mock import patch

import m2_capture_reader as binding
import m2_host_timing as host
from test_m2_joint import words
from test_m2_window_reader import sample


# Both feedback samples follow their own tick's pick. The callbacks
# arrive after the 3002 sample and share the 3003 command-lock batch.
EARLY_FEEDBACK = ((3000, 120), (3002, 20120))


def early_page():
    import m2_consume_reader as mcu

    raw = mcu.SIGNATURE + [2, 64, 0, 0, 66]
    for i, (_, sample) in enumerate(EARLY_FEEDBACK):
        stamp = 26000 + 3000 * i
        raw.extend([4 + i, 21 + i, sample, stamp - 10, stamp - 8, stamp, 0, 0])
    for i in range(64):
        t = 10000 * i + 100
        raw.extend([i + (1 if i < 3 else 3), 3000 + i, t - 30, t - 20, t])
        raw.extend([2, 5, 22, t + 10, 7, 0] if i == 3 else [0, 0, 0, 0, 4, 0])
    return raw


class Endpoint:
    def __init__(self):
        self.boot = str(uuid.uuid4())
        self.c = NS(
            mode="shadow",
            arm_pending=False,
            lock=threading.RLock(),
            feedback=NS(seq=10, enabled=False),
            trace_epoch=1,
            rx_time=0.0,
            bridge=self,
            stop_event=threading.Event(),
        )
        w, rt = sample()
        self.counters = dict(enumerate(rt + w, 135))
        self.counters.update(enumerate(early_page(), 2013))
        self.at = 0.0
        self.bound = None
        self.on_read = None
        self.reads = []

    def call(self, route, arg, timeout):
        assert not self.c.lock._is_owned() and 0 < timeout <= 0.2
        if route == "duck_m2_tag":
            assert self.bound is None
            self.bound = [
                binding.MAGIC,
                *struct.unpack("<4I", arg),
                0,
                0,
                0,
                2999,
                2,
                115200,
                115200,
                0,
                0,
            ]
            return self.bound[0]
        assert route == "duck_m2_read"
        self.reads.append(arg)
        if self.on_read:
            self.on_read(arg)
        if arg >= binding.OFFSET:
            return self.bound[arg - binding.OFFSET]
        return self.counters[arg]

    def start(self):
        cap = binding.Capture(self.c, lambda: self.at, lambda: self.boot, capacity=4)
        self.c.feedback.seq = 183350
        return cap

    def publish(self, cap):
        for i, (seq, sample_us) in enumerate(EARLY_FEEDBACK):
            t = 1_000_000_000 + i * 14_000_000
            self.c.rx_time = t / 1e9
            cap.trace.ns = lambda when=t: when
            for k in (host.RX, host.TX):
                with cap.trace.visit(self.c, k, t) as r:
                    r.frame = NS(seq=seq, sample_us=sample_us, enabled=False)
                    r.point = r.begin = r.end = t
                    r.outcome = host.PUBLISHED if k == host.RX else host.SENT
                    if k == host.TX:
                        r.command = 21 + i
                        if i:
                            r.gate = t
        self.at = self.c.rx_time


class CaptureTests(unittest.TestCase):
    def test_recovery_after_a_stale_read_is_outside_the_window(self):
        e = Endpoint()
        cap = e.start()
        e.on_read = lambda _: setattr(e, "at", 0.075)
        with self.assertRaisesRegex(RuntimeError, "stale feedback"):
            cap.collect()
        self.assertTrue(cap.trace.read_finished)
        self.assertFalse(hasattr(cap, "_board"))
        with cap.trace.visit(e.c, host.RX, 90_000_000) as mark:
            mark.point = mark.begin = mark.end = 90_000_000
            mark.outcome = host.PUBLISHED
        self.assertIsNone(cap.trace.read_window.gap)

    def test_feedback_must_remain_fresh_between_read_checks(self):
        # A page returns just after feedback has resumed. Also check a slow
        # publication despite a timely RX stamp, and uninterrupted updates.
        for history, expected in (
            ([(74_999_999, 74_999_999)], True),
            ([(75_000_000, 75_000_000)], False),
            ([(60_000_000, 80_000_000)], False),
            ([(103_623_000, 103_623_100), (110_000_000, 110_000_000)], False),
            ([(50_000_000, 50_000_100), (110_000_000, 110_000_100)], True),
        ):
            with self.subTest(history=history):
                e = Endpoint()
                cap = e.start()

                def during_page(_, history=history, e=e, cap=cap):
                    e.on_read = None
                    for rx, available in history:
                        e.at = available / 1e9
                        cap.trace.ns = lambda: round(e.at * 1e9)
                        with cap.trace.visit(e.c, host.RX, rx) as mark:
                            e.c.rx_time = rx / 1e9
                            mark.frame = NS(seq=183350, sample_us=1, enabled=False)
                            mark.point = mark.begin = mark.end = available
                            mark.outcome = host.PUBLISHED

                e.on_read = during_page
                if expected:
                    cap.collect()
                else:
                    with self.assertRaisesRegex(RuntimeError, "feedback gap"):
                        cap.collect()
                    self.assertFalse(hasattr(cap, "_board"))

    def test_cannot_substitute_recorder_producer_or_bridge(self):
        a, b = Endpoint(), Endpoint()
        x, y = a.start(), b.start()
        a.publish(x)
        b.publish(y)
        with self.assertRaises(AttributeError):
            x.trace = y.trace
        with self.assertRaises(AttributeError):
            x.tag = y.tag
        alias = NS(lock=a.c.lock)
        with (
            self.assertRaisesRegex(ValueError, "wrong trace producer"),
            x.trace.visit(alias, host.RX, 1),
        ):
            self.fail("wrong producer was admitted")
        x.collect()
        with self.assertRaisesRegex(ValueError, "incomplete"):
            x.export(None)
        b.c.bridge = a
        with self.assertRaisesRegex(ValueError, "controller replaced"):
            y.collect()

    def test_capacity_with_capture_is_one_deadline(self):
        _, rt = sample()
        w = [0x4D325731, 96, 18, 192, 96, 96, 0, 0]
        for i in range(96):
            w.extend([3001 + i, 0x10101, 0, i, i] + [0] * 13)
        rt[11:23] = [0, 96, 96, 96, 0, 0, 0, 96, 0, 0, 0, 0]
        rt[78:82] = [0] * 4
        for i in range(4):
            rt[126 + 4 * i : 130 + 4 * i] = [3001 + i, 0x1010101, 0xFFFFFFFF, 0]
        board = rt + w + words(64)
        for duration in (14.999999, 15.0, 15.000001):
            e = Endpoint()
            cap = e.start()
            e.bound[9] = 96
            e.counters = dict(enumerate(board, 135))

            def advance(_i, end=duration, mock=e):
                mock.at = mock.c.rx_time = end * len(mock.reads) / 6237

            e.on_read = advance
            if duration < 15:
                self.assertEqual(cap.collect()["capture"]["observed"], 96)
            else:
                with self.assertRaises(TimeoutError):
                    cap.collect()
            self.assertEqual(len(e.reads), 6237)

    def test_association_and_receipt(self):
        e = Endpoint()
        cap = e.start()
        e.publish(cap)
        result = cap.collect()
        proof = result["capture"]
        self.assertEqual(proof["link_baud"], 115200)
        self.assertEqual((proof["observed"], proof["without_lock"]), (2, 1))
        self.assertEqual(e.reads.count(binding.OFFSET), 3)
        self.assertEqual(e.reads[-1], binding.OFFSET)
        self.assertEqual(len(e.reads), 2 * len(e.counters) + 29)
        with tempfile.TemporaryDirectory() as d:
            name = Path(d) / "host"
            receipt = cap.export(name)
            self.assertEqual(
                receipt["host"]["sha256"], hashlib.sha256(name.read_bytes()).hexdigest()
            )
            self.assertEqual(receipt["tag"], proof["tag"])
            self.assertEqual(len(receipt["join"]["matched"]), 2)
            self.assertFalse(receipt["join"]["eligible_for_acceptance"])
        with self.assertRaisesRegex(ValueError, "spent"):
            cap.collect()

    def test_live_epoch_tag_link_or_rate_mismatch(self):
        for i in [0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13]:
            e = Endpoint()
            cap = e.start()
            e.bound[i] ^= 0x80000001
            with self.subTest(i=i), self.assertRaises(ValueError):
                cap.collect()
            with self.assertRaisesRegex(ValueError, "missing paired"):
                cap.export(None)
        e = Endpoint()
        cap = e.start()
        e.bound[10:12] = [2700000, 2700000]
        with self.assertRaisesRegex(ValueError, "unknown link rate"):
            cap.collect()

    def test_reboot_with_identical_commands(self):
        a, b = Endpoint(), Endpoint()
        cap, other = a.start(), b.start()
        self.assertNotEqual(cap.tag, other.tag)
        self.assertEqual(a.counters, b.counters)
        b.bound = a.bound
        with self.assertRaisesRegex(ValueError, "different capture"):
            other.collect()
        a.boot = str(uuid.uuid4())
        with self.assertRaisesRegex(ValueError, "host restarted"):
            cap.collect()
        e = Endpoint()
        cap = e.start()
        with (
            patch.object(binding.os, "getpid", return_value=cap.pid + 1),
            self.assertRaisesRegex(ValueError, "host restarted"),
        ):
            cap.collect()

    def test_marker_replay_is_never_acceptance(self):
        # New simulated board under the same host endpoint. If a duplicate
        # binding request survives reset, replay of *all* markers and counters
        # cannot be distinguished. Keep this counterexample explicit.
        a = Endpoint()
        cap = a.start()
        a.publish(cap)
        before = a.bound
        a.bound = None
        self.assertEqual(a.call("duck_m2_tag", cap.tag.bytes, 0.2), binding.MAGIC)
        self.assertEqual(before, a.bound)
        self.assertFalse(cap.collect()["capture"]["eligible_for_acceptance"])
        with tempfile.TemporaryDirectory() as d:
            self.assertFalse(
                cap.export(Path(d) / "raw")["join"]["eligible_for_acceptance"]
            )

    def test_failure_during_read_and_final_zero(self):
        for fault in ("unstable", "host", "zero", "deadline", "rpc"):
            e = Endpoint()
            cap = e.start()

            def fault_at(i, case=fault, board=e):
                if i == 2013:
                    if case == "host":
                        board.c.trace_epoch += 1
                    if case == "unstable":
                        board.bound[7] += 1
                    if case == "rpc":
                        raise TimeoutError("interrupted")
                if i == binding.OFFSET and board.reads.count(i) == 3:
                    if case == "zero":
                        board.bound[0] = 0
                    if case == "deadline":
                        board.at = board.c.rx_time = 15.0

            e.on_read = fault_at
            with (
                self.subTest(case=fault),
                self.assertRaises((ValueError, TimeoutError)),
            ):
                cap.collect()
            with self.assertRaisesRegex(ValueError, "spent"):
                cap.collect()
            with self.assertRaisesRegex(ValueError, "missing paired"):
                cap.export(None)

    def test_only_early_unloaded_can_bind(self):
        for attr, val in [("seq", 0), ("seq", 2999), ("enabled", True)]:
            e = Endpoint()
            setattr(e.c.feedback, attr, val)
            with self.assertRaisesRegex(ValueError, "early unloaded"):
                e.start()
            self.assertIsNone(e.bound)
        e = Endpoint()
        e.at = 0.075
        with self.assertRaisesRegex(ValueError, "early unloaded"):
            e.start()
        e = Endpoint()
        with (
            patch.object(e, "call", return_value=0),
            self.assertRaisesRegex(ValueError, "binding failed"),
        ):
            e.start()
