import threading
import unittest
from types import SimpleNamespace as NS
from unittest.mock import Mock

from m2_idle_origin import IdleOrigin


class Origin(unittest.TestCase):
    def setUp(self):
        self.now = 100_000_000
        self.origin = object()
        self.conn = NS(
            _transport=self.origin,
            _transport_lock=threading.Lock(),
            _is_connected_flag=threading.Event(),
        )
        self.conn._is_connected_flag.set()
        self.c = NS(lock=threading.RLock(), generation=3, feedback=None)
        self.c.receive = lambda raw: setattr(self.c, "feedback", raw)
        self.timer = NS(c=self.c, dispatch=Mock(return_value=1))
        self.guard = IdleOrigin(self.timer, self.conn, lambda: self.now)

    def test_time_at_both_boundaries(self):
        for at in (None, True, -1, self.now + 1, 25_000_000):
            self.assertFalse(self.guard.receive(self.origin, at, object()))
        self.assertTrue(self.guard.receive(self.origin, 25_000_001, object()))
        self.assertEqual(self.guard.dispatch(1), 1)
        self.now += 1
        self.assertEqual(self.guard.dispatch(2), 0)
        self.timer.dispatch.assert_called_once_with(1)

    def test_cached_and_delayed_after_switch(self):
        self.assertTrue(self.guard.receive(self.origin, self.now, object()))
        self.conn._transport = new = object()
        self.assertEqual(self.guard.dispatch(1), 0)
        self.assertFalse(self.guard.receive(self.origin, self.now, object()))
        self.assertTrue(self.guard.receive(new, self.now, object()))
        self.assertEqual(self.guard.dispatch(2), 1)
        self.c.generation += 1
        self.assertTrue(self.guard.receive(new, self.now, object()))
        self.assertEqual(self.guard.dispatch(3), 0)
        self.timer.dispatch.assert_called_once_with(2)

    def test_repeated_callback_cannot_refresh(self):
        raw = object()
        self.assertTrue(self.guard.receive(self.origin, self.now, raw))
        self.now += 74_000_000
        self.assertFalse(self.guard.receive(self.origin, self.now, raw))
        self.now += 1_000_000
        self.assertEqual(self.guard.dispatch(1), 0)
        self.c.feedback = object()
        self.assertEqual(self.guard.dispatch(2), 0)
        self.timer.dispatch.assert_not_called()
