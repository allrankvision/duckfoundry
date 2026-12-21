"""Local shutdown ordering tests without a bridge, model or hardware."""

import sys
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace
from unittest.mock import Mock, patch

if __package__:
    from .m2_stop_fence import AdmissionClosed, StopFence
else:
    from m2_stop_fence import AdmissionClosed, StopFence


class Shutdown(unittest.TestCase):
    def setUp(self):
        self.signal = threading.Event()
        self.guard = StopFence(self.signal)
        self.calls = []

    def test_adapter_never_certifies_write(self):
        sink = Mock()
        with self.assertRaises(RuntimeError):
            self.guard.notify_terminal(sink, b"frame")
        self.guard.stop(lambda: self.guard.notify_terminal(sink, b"frame"))
        sink.notify.assert_called_once_with("duck_command", b"frame")
        self.assertEqual(self.guard.terminal_write, "unknown")

    def test_no_retry_on_native_send_error(self):
        class Bridge:
            __module__ = "arduino.router_bridge.bridge"

        client = Bridge()
        client.notify = Mock()
        send = Mock(side_effect=ConnectionError("disconnected"))
        connected = threading.Event()
        connected.set()
        link = SimpleNamespace(send_all=send, close=Mock())
        client._connection = SimpleNamespace(
            _transport=link,
            _transport_lock=threading.Lock(),
            _is_connected_flag=connected,
        )
        modules = {
            Bridge.__module__: SimpleNamespace(Bridge=Bridge),
            "arduino.router_bridge.protocol": SimpleNamespace(
                pack_notification=Mock(return_value=b"data")
            ),
        }
        with patch.dict(sys.modules, modules):

            def attempt():
                self.guard.notify_terminal(client, b"frame")

            with self.assertRaises(ConnectionError):
                self.guard.stop(attempt)
            with self.assertRaises(RuntimeError):
                self.guard.stop(attempt)
        client.notify.assert_not_called()
        send.assert_called_once_with(b"data")
        link.close.assert_called_once_with()
        self.assertIsNone(client._connection._transport)
        self.assertFalse(connected.is_set())
        self.assertEqual(self.guard.terminal_write, "failed")

    def test_native_binding_valid_only_on_same_transport(self):
        class Bridge:
            __module__ = "router_bridge.bridge"

        client = Bridge()
        connected = threading.Event()
        link = Mock()
        client._connection = SimpleNamespace(
            _transport=link,
            _transport_lock=threading.Lock(),
            _is_connected_flag=connected,
        )
        with patch.dict(
            sys.modules,
            {
                Bridge.__module__: SimpleNamespace(Bridge=Bridge),
                "router_bridge.protocol": SimpleNamespace(
                    pack_notification=Mock(return_value=b"data")
                ),
            },
        ):
            with self.assertRaises(ConnectionError):
                self.guard.bind_terminal(client)
            connected.set()
            self.guard.bind_terminal(client)
            with self.assertRaises(RuntimeError):
                self.guard.bind_terminal(client)
            self.guard.stop(lambda: self.guard.notify_terminal(client, b"frame"))
            self.assertTrue(self.guard.terminal_current(client))
            link.send_all.assert_called_once_with(b"data")
            client._connection._transport = Mock()
            self.assertFalse(self.guard.terminal_current(client))

    def test_stop_waits_for_sender_and_serializes_callers(self):
        first = threading.Event()
        release = threading.Event()
        closing = threading.Event()
        finished = threading.Event()

        def sender(payload):
            first.set()
            self.assertTrue(release.wait(3))
            self.calls.append(payload)
            return 7

        def terminal():
            self.calls.append("disarm")
            closing.set()
            self.assertTrue(finished.wait(3))

        with ThreadPoolExecutor(3) as pool:
            inflight = pool.submit(self.guard.send, sender, "inflight")
            self.assertTrue(first.wait(3))
            stop = pool.submit(self.guard.stop, terminal)
            self.assertTrue(self.signal.wait(3))
            other = pool.submit(self.guard.stop, terminal)
            with self.assertRaises(AdmissionClosed):
                self.guard.send(self.calls.append, "late")
            self.assertEqual(self.calls, [])
            release.set()
            self.assertEqual(inflight.result(3), 7)
            self.assertTrue(closing.wait(3))
            self.assertFalse(stop.done() or other.done())
            finished.set()
            stop.result(3)
            other.result(3)
        self.guard.stop(terminal)
        self.signal.clear()  # An external event reset must not re-open this owner.
        with self.assertRaises(AdmissionClosed):
            self.guard.send(self.calls.append, "reopen")
        self.assertEqual(self.calls, ["inflight", "disarm"])

    def test_terminal_failure_cannot_look_like_a_later_success(self):
        def fail():
            self.calls.append("failed")
            raise OSError("unavailable")

        with self.assertRaises(OSError):
            self.guard.stop(fail)
        with self.assertRaisesRegex(RuntimeError, "previous"):
            self.guard.stop(fail)
        with self.assertRaises(AdmissionClosed):
            self.guard.send(fail)
        self.assertEqual(self.calls, ["failed"])

    def test_nested_sender_error_releases_reservations(self):
        with self.assertRaises(ZeroDivisionError):
            self.guard.send(self.guard.send, lambda: 1 / 0)
        self.assertEqual(self.guard.active, {})
        self.guard.stop(lambda: self.calls.append("disarm"))
        self.assertEqual(self.calls, ["disarm"])

    def test_reentrant_stop_aborts_admission_until_external_stop(self):
        def terminal():
            self.calls.append("terminal")

        with self.assertRaisesRegex(RuntimeError, "reentrant"):
            self.guard.send(self.guard.stop, terminal)
        self.assertTrue(self.signal.is_set())
        with self.assertRaises(AdmissionClosed):
            self.guard.send(terminal)
        self.guard.stop(terminal)
        self.assertEqual(self.calls, ["terminal"])

    def test_reentrant_terminal_rejected(self):
        with self.assertRaisesRegex(RuntimeError, "reentrant"):
            self.guard.stop(lambda: self.guard.stop(lambda: None))
        with self.assertRaisesRegex(RuntimeError, "previous"):
            self.guard.stop(lambda: None)
