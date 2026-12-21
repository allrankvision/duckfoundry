import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace
from unittest.mock import Mock

from m2_link_generation import capture, drop_current, publish


class LinkGeneration(unittest.TestCase):
    def setUp(self):
        self.old = Mock()
        self.c = SimpleNamespace(
            _transport_lock=threading.Lock(),
            _transport=self.old,
            _is_connected_flag=threading.Event(),
        )
        self.c._is_connected_flag.set()
        self.out = []

    def test_prior_and_absent(self):
        origin = capture(self.c)
        self.assertIs(origin, self.old)
        current = Mock()
        self.c._transport = current
        for failed in (None, origin):
            drop_current(self.c, failed)
            self.assertIs(capture(self.c), current)
            self.assertFalse(publish(self.c, failed, self.out, 1))
        self.assertTrue(publish(self.c, current, self.out, 2))
        self.assertEqual(self.out, [2])
        current.close.assert_not_called()
        origin.close.assert_not_called()

    def test_unpublished(self):
        self.c._is_connected_flag.clear()
        self.assertIsNone(capture(self.c))
        self.assertFalse(publish(self.c, self.old, self.out, 3))
        self.assertEqual(self.out, [])

    def test_concurrent_reader_and_writer_drop(self):
        def closing():
            self.assertFalse(self.c._transport_lock.locked())
            self.assertIsNone(capture(self.c))

        # A deterministic second failure after detachment while close is ongoing.
        detached = threading.Event()
        finish = threading.Event()

        def wait_close():
            closing()
            detached.set()
            self.assertTrue(finish.wait(2))

        self.old.close.side_effect = wait_close
        with ThreadPoolExecutor(1) as pool:
            first = pool.submit(drop_current, self.c, self.old)
            try:
                self.assertTrue(detached.wait(2))
                new = Mock()
                with self.c._transport_lock:
                    self.c._transport = new
                    self.c._is_connected_flag.set()
                drop_current(self.c, self.old)
                self.assertIs(capture(self.c), new)
                self.assertFalse(publish(self.c, self.old, self.out, 4))
            finally:
                finish.set()
            first.result(2)
        self.old.close.assert_called_once()
        self.assertIs(capture(self.c), new)
