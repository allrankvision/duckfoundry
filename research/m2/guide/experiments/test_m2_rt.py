import threading
import time
import unittest
from types import SimpleNamespace as NS
from unittest.mock import patch

import m2_rt_host as rt


class TestClock(unittest.TestCase):
    def setUp(self):
        self.now = 3000000000
        self.out = []
        self.c = NS(
            lock=threading.RLock(),
            arm_pending=False,
            mode="shadow",
            stop_event=threading.Event(),
            feedback=None,
            _send_motion_locked=lambda f, mode, t: self.out.append(
                (f.seq, f.sample_us, mode, t)
            ),
        )
        self.clock = rt.IdleClock(self.c)
        self.source(3000)

    def source(self, seq):
        self.c.feedback = NS(
            seq=seq, sample_us=seq * 10000, targets=(float(seq),) * 15, enabled=False
        )
        self.c.rx_time = self.now / 1e9

    def runat(self):
        with patch.object(rt.time, "monotonic_ns", return_value=self.now):
            return self.clock.dispatch(self.now)

    def test_spacing_and_reacquire(self):
        self.runat()
        self.now += 8_000_000
        self.source(3002)
        self.assertEqual(self.runat(), 6_000_000)
        self.now += 6_000_000
        self.source(3003)
        self.runat()
        self.now += 90_000_000
        self.source(3010)
        self.runat()
        self.runat()
        self.assertEqual([row[0] for row in self.out], [3000, 3003, 3010])
        self.assertTrue(
            all(
                mode == 0 and t == (float(i),) * 15 and us == i * 10000
                for i, us, mode, t in self.out
            )
        )
        self.assertEqual(self.clock.stats()["skipped"], 3)

    def test_boundaries(self):
        self.now += 75000000
        self.runat()
        self.now -= 75000001
        self.runat()
        self.source(3000)
        for k, v in [("arm_pending", True), ("mode", "policy"), ("mode", "off")]:
            old = getattr(self.c, k)
            setattr(self.c, k, v)
            self.runat()
            setattr(self.c, k, old)
        self.c.feedback.enabled = True
        self.runat()
        self.c.feedback.enabled = False
        self.c.stop_event.set()
        self.runat()
        self.assertEqual(self.out, [])

    def test_sealed(self):
        self.c.rx_time = time.monotonic()
        self.c.bridge = NS(call=lambda k, i, timeout: 0x4D325131 if i == 135 else 0)
        self.assertEqual(len(rt.rt_words(self.c)), 142)
        self.c.bridge.call = lambda k, i, timeout: 0
        with self.assertRaises(ValueError):
            rt.rt_words(self.c)
        self.c.arm_pending = True
        with self.assertRaises(RuntimeError):
            rt.rt_words(self.c)

    def test_thread(self):
        self.c.rx_time = time.monotonic()
        self.clock.start()
        try:
            self.clock.event.set()
            limit = time.monotonic() + 0.25
            while not self.out and time.monotonic() < limit:
                time.sleep(0.001)
            self.assertEqual(len(self.out), 1)
            self.assertIsNone(self.clock.error)
        finally:
            self.c.stop_event.set()
            self.clock.event.set()
            self.clock.thread.join(0.25)
        self.assertFalse(self.clock.thread.is_alive())


if __name__ == "__main__":
    unittest.main()
