"""Local socket pair only. No archive, host service or device required."""

import threading
import unittest
from collections import deque
from types import SimpleNamespace
from unittest.mock import patch

import m2_bounded_export as ipc
from m2_trace_ring import Ring


class TestBoundedExport(unittest.TestCase):
    def setUp(self):
        events = Ring(deque(maxlen=6000))
        for i in range(6000):
            events.append(
                {"kind": "tick", "cycle": i, "ns": 10 * i, "mode": "shadow", "epoch": 1}
            )
        self.owner = SimpleNamespace(
            mode="shadow",
            arm_pending=False,
            feedback=SimpleNamespace(enabled=False),
            generation=1,
            trace_epoch=1,
            trace_session="test",
            trace_events=events,
            stop_event=threading.Event(),
            lock=threading.Lock(),
        )

    def channel(self, case="normal"):
        pipe = ipc.Channel(case)
        self.addCleanup(pipe.close)
        if case != "normal":
            pipe.number = ipc.FAULT_AT - 1
        return pipe

    def denied(self, pipe, reason):
        with self.assertRaisesRegex(ipc.Refused, "^" + reason + "$"):
            pipe.exchange(self.owner, {})

    def test_full_response(self):
        pipe = self.channel()
        for number in (1, 2):
            marks = {}
            body, rows = pipe.exchange(self.owner, marks)
            self.assertEqual(body, ipc.live.encode(rows))
            self.assertEqual(marks["number"], number)
        pipe.close()
        self.assertIsNotNone(pipe.proc.poll())

    def test_busy(self):
        pipe = self.channel()
        with pipe.lock:
            self.denied(pipe, "busy")
        with self.owner.lock:
            self.denied(pipe, "contended")
        self.assertEqual(pipe.number, 0)

    def test_unsupported(self):
        pipe = self.channel()
        self.owner.trace_events.append({"kind": "unknown"})
        self.denied(pipe, "layout")
        self.assertEqual(pipe.number, 0)

    def test_state(self):
        pipe = self.channel()
        for name, value in (
            ("mode", "off"),
            ("arm_pending", True),
            ("feedback", None),
            ("feedback", SimpleNamespace(enabled=True)),
        ):
            with patch.object(self.owner, name, value):
                self.denied(pipe, "state")
        self.owner.stop_event.set()
        self.denied(pipe, "state")
        self.assertEqual(pipe.number, 0)

    def test_recheck(self):
        pipe = self.channel()
        original = ipc.receive

        def receive(*args):
            data = original(*args)
            if args[1] != ipc.REPLY.size:
                with self.owner.lock:
                    self.owner.generation += 1
            return data

        with patch.object(ipc, "receive", receive):
            self.denied(pipe, "changed")

    def test_bad_reply(self):
        original = ipc.receive
        for field, value, reason in (
            (0, 0, "header"),
            (1, ipc.MAX_BODY + 1, "header"),
            (1, 0, "header"),
            (4, bytes(32), "digest"),
        ):
            with self.subTest(field=field, value=value):
                pipe = self.channel()

                def receive(*args, index=field, change=value):
                    data = original(*args)
                    if args[1] == ipc.REPLY.size:
                        header = list(ipc.REPLY.unpack(data))
                        header[index] = change
                        return ipc.REPLY.pack(*header)
                    return data

                with patch.object(ipc, "receive", receive):
                    self.denied(pipe, reason)
                self.denied(pipe, "retired")
                pipe.close()

    def test_eof(self):
        pipe = self.channel("eof")
        self.denied(pipe, "closed")
        self.denied(pipe, "retired")

    def test_slow_drip(self):
        pipe = self.channel("slow")
        self.denied(pipe, "timeout")
        self.denied(pipe, "retired")
        self.assertEqual(pipe.proc.wait(2), 0)

    def test_blocked(self):
        pipe = self.channel("blocked")
        self.denied(pipe, "timeout")
        self.denied(pipe, "retired")
        pipe.close()
        self.assertIsNotNone(pipe.proc.poll())

    def test_cancel(self):
        pipe = self.channel("cancel")
        started = threading.Event()
        original = ipc.snapshot

        def capture(events):
            started.set()
            return original(events)

        def stop():
            if started.wait(1):
                pipe.cancel()

        canceller = threading.Thread(target=stop)
        with patch.object(ipc, "snapshot", capture):
            canceller.start()
            self.denied(pipe, "cancelled")
            canceller.join(2)
        self.assertFalse(canceller.is_alive())
        self.denied(pipe, "retired")


class TestFaultReview(unittest.TestCase):
    def test_withhold_preserves_wall_time_and_seq(self):
        from m2_export_fault_review import withhold

        rows = [
            (1, 1000, 1, 900),
            (2, 1001, 2, 950),
            (3, 101000, 3, 100000),
            (4, 101001, 4, 100001),
        ]
        self.assertEqual(
            withhold(rows, 1001), [rows[0], (2, 1001, 0, 0), (3, 101000, 0, 0), rows[3]]
        )
        self.assertEqual(rows[1][2], 2)

    def test_synthetic_expiration(self):
        import m2_export_exit as gate
        from m2_export_fault_review import withhold

        rows = [(i, 10000 * i, i, 10000 * i - 1000) for i in range(1, 30)]
        self.assertEqual(gate.reference(rows)[2], 0)
        result = gate.reference(withhold(rows, 30000))
        self.assertEqual(result[1:3], (10, 3))
        self.assertEqual(result[-2:], (81000, 17))
