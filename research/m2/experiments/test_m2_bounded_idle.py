import socket
import threading
import time
import unittest
from types import SimpleNamespace
from unittest.mock import Mock

from m2_bounded_idle import BoundedIdle
from m2_stop_fence import AdmissionClosed


class Bounded(unittest.TestCase):
    def setUp(self):
        a, b = socket.socketpair()
        self.addCleanup(a.close)
        self.addCleanup(b.close)
        self.peer = b
        self.link = SimpleNamespace(_sock=a, _send_lock=threading.Lock(), close=a.close)
        self.flag = threading.Event()
        self.codec = Mock()
        self.codec.pack_notification.return_value = b"sample"
        a.setblocking(False)
        self.writer = BoundedIdle(self.link, self.codec, self.flag)

    def test_blocking_rejected(self):
        self.link._sock.setblocking(True)
        self.assertRaises(ValueError, BoundedIdle, self.link, self.codec, self.flag)

    def test_age_and_single_attempt(self):
        now = time.monotonic_ns()
        self.assertRaises(ValueError, self.writer.send, now + 1000000000)
        self.assertEqual(self.writer.send(now - 75000000), "lock_timeout")
        self.assertRaises(ValueError, self.writer.send, now)
        self.writer.stop()
        self.writer.stop()
        self.assertRaises(AdmissionClosed, self.writer.send, now)
        self.assertEqual(self.peer.recv(100), b"sample")

    def test_partial_invalidates_stream(self):
        self.writer.sock = Mock()
        self.writer.sock.send.return_value = 1
        self.assertEqual(self.writer.send(time.monotonic_ns()), "partial")
        self.assertEqual(self.peer.recv(100), b"")
        self.writer.sock = self.link._sock
        self.assertRaises(TimeoutError, self.writer.stop)
        self.assertTrue(self.writer.fence.failed)
        self.assertRaises(RuntimeError, self.writer.stop)

    def test_failed_stop_closes_admission(self):
        self.peer.close()
        self.assertRaises(TimeoutError, self.writer.stop)
        self.assertRaises(AdmissionClosed, self.writer.send, time.monotonic_ns())
        self.assertFalse(self.link._send_lock.locked())
