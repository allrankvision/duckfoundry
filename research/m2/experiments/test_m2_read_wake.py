"""Deterministic admission and cancellation checks for the isolated reader."""

import threading
import time
import unittest
from types import SimpleNamespace as NS
from unittest.mock import Mock, patch

import m2_host_timing as timing
from m2_stop_lifecycle import Trial


class Wake(unittest.TestCase):
    def setUp(self):
        fixed = patch.object(time, "monotonic", return_value=1000.0)
        fixed.start()
        self.addCleanup(fixed.stop)
        self.signal = timing.ReadoutSignal()
        self.c = NS(
            lock=threading.RLock(),
            mode="shadow",
            arm_pending=False,
            trace_epoch=1,
            stop_event=self.signal,
            rx_time=time.monotonic(),
            last_error="",
            feedback=NS(seq=timing.FINISH_SEQ, sample_us=1000, enabled=False),
        )
        self.trace = timing.Trace(self.c.lock)
        self.worker = NS(is_alive=lambda: True)
        self.clock = NS(error="", thread=self.worker)
        self.capture = Mock()

    def visit(self, kind=timing.TX, result=timing.SENT, fail=False):
        with self.trace.visit(self.c, kind, 1) as mark:
            mark.frame = self.c.feedback
            mark.outcome = result
            if fail:
                raise ValueError("failed send")

    def wait(self):
        Trial._wait(self.c, self.worker, self.clock, self.capture)

    def test_latched_after_unlock_leaves_stop_clear(self):
        check = self.signal.sent_finish

        def notify():
            self.assertFalse(self.c.lock._is_owned())
            check()

        with patch.object(self.signal, "sent_finish", side_effect=notify) as send:
            self.visit()
            send.assert_called_once()
        self.assertTrue(self.signal.wait_readout(0))
        self.assertFalse(self.signal.wait(0))
        self.signal.set()
        self.assertTrue(self.signal.wait(0))

    def test_stop_alone_wakes_both(self):
        self.signal.set()
        self.assertTrue(self.signal.wait_readout(0))
        self.assertTrue(self.signal.wait(0))
        with self.assertRaisesRegex(RuntimeError, "stopped"):
            self.wait()

    def test_only_successful_idle_finish_tx(self):
        self.visit(timing.RX, timing.PUBLISHED)
        for outcome in (timing.DEFERRED, timing.REJECTED, timing.FAILED):
            self.visit(result=outcome)
        self.c.feedback.seq -= 1
        self.visit()
        self.c.feedback.seq += 1
        with self.c.lock:
            self.visit()
        with self.assertRaisesRegex(ValueError, "failed send"):
            self.visit(fail=True)
        self.c.feedback.enabled = True
        self.visit()
        self.c.feedback.enabled = False
        self.c.arm_pending = True
        self.visit()
        self.assertFalse(self.signal.wait_readout(0))

    def test_overflow_does_not_wake(self):
        self.trace = timing.Trace(self.c.lock, capacity=1)
        self.visit(result=timing.DEFERRED)
        self.visit()
        self.assertFalse(self.signal.wait_readout(0))

    def after_wake(self, change, notified=True):
        self.c.feedback.seq -= 1

        def wake(timeout):
            self.assertEqual(timeout, 0.05)
            self.assertFalse(self.c.lock._is_owned())
            self.c.feedback.seq += 1
            change()
            return notified

        with patch.object(self.signal, "wait_readout", side_effect=wake) as wakeup:
            self.wait()
            wakeup.assert_called_once()

    def test_wake_rechecks_epoch(self):
        self.after_wake(lambda: None)
        self.assertEqual(self.capture.check_epoch.call_count, 2)

    def test_preserves_poll_as_fallback(self):
        self.after_wake(lambda: None, False)
        self.assertEqual(self.capture.check_epoch.call_count, 2)

    def test_wake_cannot_override_expired_feedback(self):
        with self.assertRaisesRegex(RuntimeError, "stale feedback"):
            self.after_wake(lambda: setattr(self.c, "rx_time", time.monotonic() - 0.08))

    def test_stop_wins_over_finish(self):
        with self.assertRaisesRegex(RuntimeError, "stopped"):
            self.after_wake(self.signal.set)

    def test_worker_required_after_wake(self):
        with self.assertRaisesRegex(RuntimeError, "worker unavailable"):
            self.after_wake(lambda: setattr(self.clock, "error", "offline"))

    def test_regression_cannot_spin(self):
        with self.assertRaisesRegex(RuntimeError, "regressed"):
            self.after_wake(lambda: setattr(self.c.feedback, "seq", 0))

    def test_replaced_signal_fails_closed(self):
        with self.assertRaisesRegex(RuntimeError, "stopped"):
            self.after_wake(
                lambda: setattr(self.c, "stop_event", timing.ReadoutSignal())
            )
