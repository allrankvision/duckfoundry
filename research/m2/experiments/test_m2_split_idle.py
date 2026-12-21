import threading
import time
import unittest
from pathlib import Path
from types import SimpleNamespace as NS

import m2_split_idle as split
from m2_host_timing import method
from m2_stop_fence import AdmissionClosed, StopFence

SOURCE = (
    Path(__file__).resolve().parents[1]
    / "runs/m2-controller-20261219-p0-rt02/probe01/host/posture_cockpit.py"
)


@unittest.skipUnless(SOURCE.exists(), "needs rt02")
class TestSplit(unittest.TestCase):
    def setUp(self):
        self.calls = []

        def send(name, packet):
            self.assertFalse(self.c.lock._is_owned())
            self.calls.append(packet)
            self.hook()

        def encode(seq, source, mode, target):
            self.assertTrue(self.c.lock._is_owned())
            return seq, source, mode, tuple(target)

        self.hook = lambda: None
        raw = SOURCE.read_bytes()
        admitted = split.derive(raw, encode, 0.15)
        scope = {"threading": threading}
        for name in ("__init__", "ready"):
            exec(method(raw.decode(), "IdleClock", name), scope)  # noqa: S102 - derive checked the pinned source
        flag = threading.Event()
        self.c = NS(
            lock=threading.RLock(),
            feedback=NS(seq=3000, enabled=False, sample_us=123, targets=[1] * 15),
            seq=0xFFFFFFFF,
            sent=0,
            bridge=NS(notify=send),
            bridge_recovery=None,
            mode="shadow",
            arm_pending=False,
            generation=2,
            stop_event=flag,
            _m2_fence=StopFence(flag),
            _m2_stopping=AdmissionClosed,
            _command_tx_at=None,
            rx_time=time.monotonic(),
        )
        self.timer = type("Clock", (), {k: scope[k] for k in ("__init__", "ready")})(
            self.c
        )
        self.run_once = split.SplitIdle(self.timer, admitted).dispatch

    def test_new_source_during_write(self):
        def advance():
            with self.c.lock:
                self.c.feedback.seq += 2
                self.c.feedback.targets[0] = 4
                self.c.rx_time = time.monotonic()
                self.assertRaises(ValueError, self.run_once, time.monotonic_ns())

        self.c.rx_time -= 0.03
        self.hook = advance
        self.run_once(time.monotonic_ns())
        self.assertGreaterEqual(self.timer.last_return_age_ns, 30000000)
        self.assertEqual(self.timer.slot, 1500)
        self.assertEqual(self.calls, [(0, 123, 0, (1,) * 15)])

    def test_failures(self):
        for reason in ("generation", "error"):

            def fail(reason=reason):
                if reason == "error":
                    raise OSError()
                self.c.generation += 1

            self.hook = fail
            with self.assertRaises((ValueError, OSError)):
                self.run_once(time.monotonic_ns())
            self.assertTrue(self.c.stop_event.is_set())
            self.assertFalse(self.c._m2_fence.active)
            self.assertEqual(self.c.sent, 0)
            self.assertRaises(ValueError, self.run_once, time.monotonic_ns())
            self.setUp()

    def test_ineligible(self):
        self.c.rx_time -= 0.08
        self.run_once(time.monotonic_ns())
        self.c.rx_time = time.monotonic()
        self.c.feedback.enabled = True
        self.run_once(time.monotonic_ns())
        self.c.feedback.enabled = False
        self.c.stop_event.set()
        self.run_once(time.monotonic_ns())
        self.assertFalse(self.calls)
        self.assertEqual(self.c.seq, 0xFFFFFFFF)

    def test_wrong_version(self):
        self.assertRaises(ValueError, split.derive, b"wrong", None, 0)
