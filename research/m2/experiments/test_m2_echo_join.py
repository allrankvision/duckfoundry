import unittest

import m2_echo_join as join


class EchoJoinTest(unittest.TestCase):
    def test_bounds(self):
        self.assertEqual(join.classify(74999, 74999), "fresh")
        self.assertEqual(join.classify(74999, 75000), "unknown")
        self.assertEqual(join.classify(75000, None), "expired")
        for lo, hi in ((1, 0), (-1, None), (1, True)):
            with self.assertRaises(ValueError):
                join.classify(lo, hi)

    def test_prefix_without_echo(self):
        w = join.Window()
        a = w.observe(100, 100000000, 0, None)
        self.assertEqual(join.bounds(a, 100000000, 100)["state"], "unknown")
        b = w.observe(10100, 110000000, 2, 105000000)
        self.assertEqual(join.bounds(b, 110000000, 10100)["state"], "fresh")
        self.assertIsNone(join.bounds(a, 100000000, 100)["high"])
        with self.assertRaises(ValueError):
            w.observe(20100, 120000000, 0, None)

    def test_repeated_echo(self):
        w = join.Window()
        w.observe(100, 100000000, 1, 99000000)
        b = w.observe(80100, 180000000, 1, 99000000)
        self.assertEqual(join.bounds(b, 180000000, 80100)["state"], "fresh")
        self.assertEqual(join.bounds(b, 180000000, 100)["state"], "expired")
        for now, source in [(179999999, 100), (180000000, 80101)]:
            with self.assertRaises(ValueError):
                join.bounds(b, now, source)

    def test_clock_envelope(self):
        for rate in (950, 1000, 1050):
            w = join.Window()
            for sample in range(100, 900000, 10000):
                true = 100000000 + sample * rate
                delay = 90000 if sample > 500000 else 3000
                a = w.observe(sample, true + delay * rate, sample, true - 2000000)
                b = join.bounds(a, true + delay * rate, 100)
                self.assertLessEqual(b["low"], delay + sample - 100)
                self.assertGreaterEqual(b["high"], delay + sample - 100)

    def test_same_tick_replacement(self):
        rows = [
            (200, 210, 220, 230, [(190, 1, 2999, 100)]),
            (75080, 75090, 75099, 75099, []),
        ]
        self.assertIsNone(join.first_expiry(rows))
        rows.append((75100, 75110, 75120, 75130, [(75101, 2, 3001, 75099)]))
        failure = join.first_expiry(rows)
        self.assertEqual(failure, (3002, (190, 1, 2999, 100), 75090))
        self.assertNotIn("timing", join.handoff(failure, []))

    def test_precedence(self):
        failure = (3002, (190, 1, 2999, 100), 70100)
        for lo, hi, state in [
            (60000, 69999, "submit_before"),
            (70001, None, "submit_after"),
            (70000, 70000, "unknown"),
            (65000, None, "unknown"),
        ]:
            e = {
                "command": 2,
                "tick": 3002,
                "prior_at_start": {"low": lo, "high": hi},
                "prior_at_rx": 78000,
                "start": {},
                "rx": 8000,
                "take": 8100,
            }
            self.assertEqual(join.handoff(failure, [e])["timing"], state)
            with self.assertRaises(ValueError):
                join.handoff(failure, [dict(e, command=3)])

    def test_unsupported_trace(self):
        p = (190, 1, 2999, 100)
        for packets in ([p, p], [p]):
            with self.assertRaises(ValueError):
                join.first_expiry([(75100, 75100, 75100, 75100, packets)])
