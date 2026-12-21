"""Synthetic native transport, no Bridge import or device I/O."""

import errno
import select
import socket
import threading
import time
import unittest
from types import SimpleNamespace as NS
from unittest.mock import Mock, patch

from m2_stock_compact import Journal, instrument
from m2_stop_fence import AdmissionClosed, StopFence


class Periodic(unittest.TestCase):
    def setUp(self):
        self.g = StopFence(threading.Event())
        poll = patch("m2_stop_fence.select.poll")
        self.ready = poll.start().return_value.poll
        self.addCleanup(poll.stop)
        self.ready.return_value = [(9, select.POLLOUT)]
        self.old = Mock()
        self.old._send_lock = threading.Lock()
        self.old._sock.send.return_value = 5
        self.conn = NS(
            _transport_lock=threading.Lock(),
            _is_connected_flag=threading.Event(),
            _transport=self.old,
        )
        self.conn._is_connected_flag.set()
        self.c = NS(seq=7, bridge=Mock(), _m2_fence=self.g, rx_time=time.monotonic())
        self.pack = Mock(return_value=b"frame")
        native = patch.object(
            self.g, "_native", return_value=(self.conn, NS(pack_notification=self.pack))
        )
        native.start()
        self.addCleanup(native.stop)
        self.g.bind_terminal(self.c.bridge)

    def dispatch(self):
        self.g.send(self.g.notify_periodic, self.c, 8, b"pulse")

    def test_stable(self):
        self.dispatch()
        self.assertEqual(self.c.seq, 8)
        self.old._sock.send.assert_called_once_with(b"frame", socket.MSG_DONTWAIT)
        self.assertFalse(self.g.signal.is_set())

    def test_expired_exactly_on_lock_acquisition(self):
        self.c.rx_time = 1
        with (
            patch(
                "m2_stop_fence.time.monotonic_ns", side_effect=[1074999999, 1075000000]
            ),
            self.assertRaises(TimeoutError),
        ):
            self.dispatch()
        self.assertFalse(self.old._send_lock.locked())
        self.assertEqual(self.c.seq, 7)
        self.old._sock.send.assert_not_called()
        self.assertTrue(self.g.signal.is_set())
        self.assertIs(self.conn._transport, self.old)

    def test_short_write_quarantines_link(self):
        self.old._sock.send.return_value = 2
        with self.assertRaises(ConnectionError):
            self.dispatch()
        self.assertIsNone(self.conn._transport)
        self.old.close.assert_called_once()
        self.assertEqual(self.c.seq, 8)
        self.assertFalse(self.old._send_lock.locked())

    def test_no_space_before_write(self):
        self.ready.return_value = []
        with self.assertRaises(BlockingIOError):
            self.dispatch()
        self.ready.assert_called_once_with(0)
        self.old._sock.send.assert_not_called()
        self.assertEqual(self.c.seq, 7)
        self.assertIs(self.conn._transport, self.old)

    def test_hung_up(self):
        self.ready.return_value = [(9, select.POLLHUP | select.POLLOUT)]
        with self.assertRaises(ConnectionError):
            self.dispatch()
        self.old._sock.send.assert_not_called()
        self.assertIsNone(self.conn._transport)

    def test_full_socket_is_not_a_truncated_stream(self):
        self.old._sock.send.side_effect = BlockingIOError(errno.EAGAIN, "full")
        with self.assertRaises(BlockingIOError):
            self.dispatch()
        self.assertEqual(self.c.seq, 7)
        self.assertIs(self.conn._transport, self.old)
        self.old.close.assert_not_called()
        self.assertTrue(self.g.signal.is_set())
        self.assertFalse(self.old._send_lock.locked())

    def test_completed_late_is_not_retried(self):
        self.c.rx_time = 1
        with (
            patch(
                "m2_stop_fence.time.monotonic_ns",
                side_effect=[1074999998, 1074999999, 1075000000],
            ),
            self.assertRaises(TimeoutError),
        ):
            self.dispatch()
        self.old._sock.send.assert_called_once()
        self.assertTrue(self.g.signal.is_set())
        self.assertEqual(self.c.seq, 8)

    def test_swap_during_pack(self):
        new = Mock()

        def swap(*_):
            self.conn._transport = new
            return b"data"

        self.pack.side_effect = swap
        with self.assertRaises(ConnectionError):
            self.dispatch()
        self.assertEqual(self.c.seq, 7)
        self.old._sock.send.assert_not_called()
        new.send_all.assert_not_called()
        with self.assertRaises(AdmissionClosed):
            self.dispatch()

    def test_stop_during_pack(self):
        def cancel(*_):
            self.g.signal.set()
            return b"data"

        self.pack.side_effect = cancel
        with self.assertRaises(AdmissionClosed):
            self.dispatch()
        self.assertEqual(self.c.seq, 7)
        self.old._sock.send.assert_not_called()

    def test_late_error_does_not_drop_replacement(self):
        new = Mock()

        def fail(*_):
            self.conn._transport = new
            raise BrokenPipeError

        self.old._sock.send.side_effect = fail
        with self.assertRaises(ConnectionError):
            self.dispatch()
        self.assertTrue(self.conn._is_connected_flag.is_set())
        self.assertIs(self.conn._transport, new)
        new.close.assert_not_called()
        self.assertEqual(self.c.seq, 8)
        self.assertTrue(self.g.signal.is_set())
        with self.assertRaises(ConnectionError):
            self.g.stop(lambda: self.g.notify_terminal(self.c.bridge, b"stop"))
        new.send_all.assert_called_once()
        self.assertFalse(self.g.terminal_current(self.c.bridge))

    def test_compact_preserves_refusal(self):
        body = """def send(self,fb,command_mode,target):
        number = (self.seq+1)&0xffffffff
        packet = encode_command(number, fb.sample_us, command_mode, target)
        self._m2_fence.notify_periodic(self, number, packet)"""
        scope = {"encode_command": lambda *args: b"pulse"}
        exec(instrument(body, inline=True), scope)  # noqa: S102 - literal fixture
        self.c.mode = "shadow"
        self.c.lock = threading.RLock()
        self.c._m2_compact = NS(tag=b"fixture", log=Journal(1))
        self.conn._transport = Mock()
        with self.c.lock, self.assertRaises(ConnectionError):
            self.g.send(scope["send"], self.c, NS(seq=12, sample_us=100), 0, [])
        (row,) = self.c._m2_compact.log.records()
        self.assertEqual((row[0], row[-1], self.c.seq), (8, 0, 7))
        self.c.bridge.notify.assert_not_called()
