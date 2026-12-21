import threading
import time
import unittest
from types import SimpleNamespace as NS
from unittest.mock import Mock

from m2_write_gate import WriteGate


class WriteChecks(unittest.TestCase):
    def setUp(self):
        self.link = NS(_sock=Mock(), _send_lock=threading.Lock(), close=Mock())
        self.link._sock.send.return_value = 2
        self.conn = NS(
            _transport=self.link,
            _transport_lock=threading.Lock(),
            _is_connected_flag=threading.Event(),
        )
        self.conn._is_connected_flag.set()
        self.c = NS(
            lock=threading.Lock(),
            generation=1,
            stop_event=threading.Event(),
            mode="shadow",
            arm_pending=False,
            bridge_recovery=None,
            feedback=NS(enabled=False),
        )
        self.writer = self.c.bridge = WriteGate(
            NS(connection=self.conn, generation=1, timer=NS(c=self.c))
        )

    def write(self):
        result = self.writer.commit(self.link, time.monotonic_ns(), b"xx")
        for lock in (self.c.lock, self.conn._transport_lock, self.link._send_lock):
            self.assertFalse(lock.locked())
        return result

    def test_switch_while_full(self):
        def replace(packet):
            self.conn._transport = object()
            raise BlockingIOError

        self.link._sock.send.side_effect = replace
        self.assertEqual(self.write(), "replaced")
        self.link._sock.send.assert_called_once()

    def test_abort_conditions(self):
        for name, value in (
            ("generation", 2),
            ("mode", "other"),
            ("bridge", None),
            ("arm_pending", True),
            ("bridge_recovery", object()),
            ("feedback", NS(enabled=True)),
        ):
            old = getattr(self.c, name)
            setattr(self.c, name, value)
            self.assertEqual(self.write(), "stopped")
            setattr(self.c, name, old)
        self.c.stop_event.set()
        self.assertEqual(self.write(), "stopped")
        self.link._sock.send.assert_not_called()

    def test_expiry_and_partial(self):
        self.assertEqual(
            self.writer.commit(self.link, time.monotonic_ns() - 75000000, b"xx"),
            "expired",
        )
        self.link._sock.send.assert_not_called()
        self.link._sock.send.return_value = 1
        self.assertEqual(self.write(), "partial")
        self.link.close.assert_called_once()
