"""Independent all-pairs checks and counterexamples for passive latency bounds."""

import random
import unittest

from m2_stock_age import bounds, echo_limits, summarize
from m2_stock_window import MOD
from test_m2_stock_window import event


class AgeTest(unittest.TestCase):
    def test_all_pairs_and_wrap(self):
        rng = random.Random(505)
        rows = []
        for n in range(1, 201):
            row = event(n)
            row["seq"] = (MOD - 50 + n) % MOD
            stamp = (rows[-1]["rx_ns"] if rows else 10**16) + rng.randint(1, 23000000)
            row.update(rx_ns=stamp, ns=stamp + 10)
            rows.append(row)
        for ppm in (0, 1000, 10000, 100000):
            for j, result in enumerate(bounds(rows, ppm)):
                latest = min(
                    rows[i]["rx_ns"] * 1000
                    + ((j - i) * 10000 + 1) * (1000000 + ppm)
                    + 4000000
                    for i in range(max(0, j - 50), j + 1)
                )
                self.assertEqual(
                    result["callback_floor_us"],
                    max(0, (rows[j]["rx_ns"] * 1000 - latest) // 1000000),
                )

    def test_constant_latency_is_invisible(self):
        rows = [event(i) for i in range(1, 5)]
        for row in rows:
            row["rx_ns"] += 500000000
            row["ns"] += 500000000
        self.assertEqual(summarize(rows, 0)["peak"]["callback_floor_us"], 0)

    def test_hidden_burst_and_boundary(self):
        a, b = event(1), event(2)
        for delay in (75004999, 75005000):
            b.update(rx_ns=20000000 + delay, ns=20000001 + delay)
            report = summarize([a, b], 0)
            self.assertEqual(
                report["short_local_interval_despite_backlog"], int(delay == 75005000)
            )

    def test_delay_after_callback_is_separate(self):
        a, b = event(1), event(2)
        b["ns"] += 90000000
        report = summarize([a, b], 1000)
        self.assertEqual(report["late_at_record"], 1)
        self.assertEqual(report["late_at_callback"], 0)

    def test_bad_rate_or_discontinuity(self):
        for ppm in (-1, False, 100001):
            with self.assertRaises(ValueError):
                summarize([event(1), event(2)], ppm)
        with self.assertRaises(ValueError):
            summarize([event(1), event(3)], 1000)

    def test_source_publication_and_wrap(self):
        rows = [event(i) for i in range(1, 15)]
        for r in rows[4:]:
            r["command_seq"] = 11
        self.assertEqual(echo_limits(rows, 10000)[0]["latest_possible_source"], 4)
        for r in rows[2:]:
            r["ns"] += 90000000
        self.assertEqual(
            echo_limits(rows, 10000),
            [
                {
                    "command": 11,
                    "first": 5,
                    "last": 14,
                    "latest_possible_source": 2,
                    "first_floor_us": 30000,
                    "last_floor_us": 120000,
                    "first_at_limit": 10,
                }
            ],
        )
        for r in rows[:2]:
            r["ns"] += 90000000
        self.assertIsNone(echo_limits(rows, 10000)[0]["latest_possible_source"])

    def test_missing_transition_or_reuse(self):
        rows = [event(i) for i in range(1, 15)]
        self.assertEqual(echo_limits(rows, 0), [])
        rows[1]["command_seq"] += MOD // 2 - 1
        rows[2]["command_seq"] = MOD - 1
        with self.assertRaisesRegex(ValueError, "reused"):
            echo_limits(rows, 0)
