import threading
import unittest
from types import SimpleNamespace as NS
from unittest.mock import patch

from m2_rt_spacing import GAP, CompletionClock, replay


class CompletionTest(unittest.TestCase):
    def test_preempted_before_notify(self):
        now = 1000000000
        calls = []

        def notify(fb, mode, targets):
            nonlocal now
            self.assertEqual(mode, 0)
            self.assertEqual(fb.targets, targets)
            now += 2100000 if not calls else 0
            calls.append((now, fb.seq))
            now += 500000

        def frame(seq):
            return NS(seq=seq, targets=(seq,) * 15, enabled=False)

        c = NS(
            lock=threading.RLock(),
            mode="shadow",
            feedback=frame(3000),
            rx_time=1.0,
            stop_event=threading.Event(),
            arm_pending=False,
            _send_motion_locked=notify,
        )
        clock = CompletionClock(c)
        with patch("time.monotonic_ns", side_effect=lambda: now):
            self.assertEqual(clock.dispatch(now), 0)
            now = 1014000000
            c.feedback = frame(3002)
            self.assertEqual(clock.dispatch(now), 2600000)
            now += 2600000
            c.feedback = frame(3003)
            self.assertEqual(clock.dispatch(now), 0)
            self.assertEqual(calls[-1][1], 3003)
            self.assertGreaterEqual(calls[1][0] - calls[0][0], GAP)
            c.feedback = frame(3004)
            c.arm_pending = True
            now += 30000000
            clock.dispatch(now)
            self.assertEqual(len(calls), 2)

    def test_replay_exposes_conflict(self):
        rx = [
            NS(seq=i + 3000, ns=v * 1000000, rx_ns=v * 1000000)
            for i, v in enumerate([0, 4, 12, 15, 17, 23, 35, 55])
        ]
        tx = [
            NS(seq=k, source=i + 3000, mode=0, begin=v * 1000000, end=(v + 1) * 1000000)
            for k, (v, i) in enumerate([(2, 0), (14, 2), (18, 4), (36, 6)])
        ]
        out = replay(rx, tx)
        self.assertEqual(out["lost_commands"], [2])
        self.assertEqual(out["changed_sources"], [[1, 3002, 3004]])
        self.assertFalse(out["hardware_clearance"])
        tx[0].mode = 1
        with self.assertRaises(ValueError):
            replay(rx, tx)
