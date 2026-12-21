"""Offline interleavings of a failed read RPC and controller publications."""

import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace
from unittest.mock import patch

import m2_host_timing as host
from test_m2_capture import Endpoint


class FreezeTests(unittest.TestCase):
    def setUp(self):
        self.endpoint = Endpoint()
        self.capture = self.endpoint.start()
        self.trace = self.capture.trace

    def publish(self, stamp):
        c = self.endpoint.c
        self.trace.ns = lambda: stamp
        with self.trace.visit(c, host.RX, stamp) as mark:
            c.rx_time = stamp / 1e9
            c.feedback = SimpleNamespace(
                seq=c.feedback.seq + 1, enabled=False, sample_us=stamp // 1000
            )
            mark.frame = c.feedback
            mark.point = mark.begin = mark.end = stamp
            mark.outcome = host.PUBLISHED

    def test_rpc_failure_joins_inflight_observation_and_preserves_first_gap(self):
        inside = threading.Event()
        closing = threading.Event()
        finish = self.trace.finish_read_window
        failure = OSError("read failed")

        def close():
            closing.set()
            finish()

        with ThreadPoolExecutor(max_workers=1) as pool:

            def rpc(_):
                window = self.trace.read_window
                observe = window.observe

                def pause(rx, available):
                    inside.set()
                    self.assertTrue(closing.wait(3))
                    self.assertFalse(self.trace.read_finished)
                    observe(rx, available)

                window.observe = pause
                self.rx = pool.submit(self.publish, 80_000_000)
                self.assertTrue(inside.wait(3))
                raise failure

            self.endpoint.on_read = rpc
            hook = patch.object(self.trace, "finish_read_window", close)
            with hook, self.assertRaises(OSError) as caught:
                self.capture.collect()
            self.assertIs(caught.exception, failure)
            self.assertTrue(self.trace.read_finished)
            window = self.trace.read_window
            self.assertEqual(window.gap, (0, 80_000_000, 80_000_000))
            self.rx.result(timeout=3)
        self.publish(170_000_000)
        self.assertEqual(window.rx_ns, 80_000_000)
        self.assertEqual(window.gap, (0, 80_000_000, 80_000_000))
        self.assertFalse(hasattr(self.capture, "_board"))

    def test_timeout_closes_without_waiting_for_controller(self):
        held = threading.Event()
        release = threading.Event()

        def hold_controller():
            with self.endpoint.c.lock:
                held.set()
                self.assertTrue(release.wait(3))

        def rpc(_):
            self.worker = pool.submit(hold_controller)
            self.assertTrue(held.wait(3))
            raise TimeoutError("RPC expired")

        self.endpoint.on_read = rpc
        with ThreadPoolExecutor(max_workers=1) as pool:
            try:
                with self.assertRaisesRegex(TimeoutError, "RPC expired"):
                    self.capture.collect()
                self.assertTrue(self.trace.read_finished)
            finally:
                release.set()
            self.worker.result(timeout=3)
        self.publish(90_000_000)
        self.assertIsNone(self.trace.read_window.gap)
        self.assertEqual(self.trace.read_window.rx_ns, 0)
        with self.assertRaisesRegex(RuntimeError, "already closed"):
            self.trace.check_read_window(0.09, 0.09)
