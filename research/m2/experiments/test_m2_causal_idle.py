import unittest

import m2_causal_idle as c
from m2_causal_idle import MS
from m2_dispatch_window import ROOT


def row(seq, ms):
    return (seq, seq * 10000, 0, 0, 0, 0, 0, 225, 32767, *([0] * 7), ms * MS, ms * MS)


class Idle(unittest.TestCase):
    def test_equal_timer_and_no_flush(self):
        rows = [row(2, 0), row(3, 1), row(4, 5), row(6, 17), row(8, 25)]
        sent = list(c.schedule(rows, [], MS, MS))
        self.assertEqual(sent, [(3, 2 * MS, 3 * MS), (6, 18 * MS, 19 * MS)])
        self.assertEqual(list(c.schedule(rows[:-1], [], MS, MS)), sent[:1])

    def test_pause_and_expiry(self):
        rows = [row(2, 0), row(4, 10), row(6, 40)]
        self.assertEqual(
            list(c.schedule(rows, [(MS, 5 * MS), (6 * MS, 12 * MS)], MS, MS)),
            [(2, 5 * MS, 12 * MS), (4, 26 * MS, 27 * MS)],
        )
        self.assertEqual(list(c.schedule([row(2, 0), row(4, 100)], [], 75 * MS, 0)), [])

    def test_earlier_replacement_keeps_pause_and_slot(self):
        rows = [row(2, 0), row(3, 5), row(4, 30)]
        pauses = [(5 * MS, 7 * MS), (6 * MS, 8 * MS)]
        self.assertEqual(
            list(c.schedule(rows, pauses, MS, MS, even_wait=10 * MS)),
            [(3, 8 * MS, 9 * MS)],
        )
        self.assertEqual(
            list(c.schedule(rows[::2], [], MS, MS, even_wait=10 * MS)),
            [(2, 11 * MS, 12 * MS)],
        )

    def test_bound_matches_direct(self):
        rows = [row(i, 10 * i + int(i % 7 == 0) * 4) for i in range(125)]
        upper = c.upper_times(rows)
        for r in rows:
            self.assertEqual(
                upper[r[0]],
                min(
                    a[16] - 990 * (a[1] - r[1]) + 5000
                    for a in rows
                    if 0 <= a[1] - r[1] <= 500000
                ),
            )

    @unittest.skipUnless(
        (ROOT / "m2-controller-20261219-p0-watch/probe01/info.json").exists(),
        "local traces",
    )
    def test_neighbor(self):
        result = c.run("19-p0-watch", (0, 10 * MS, 12 * MS))
        base = result["500000/1000000"]
        self.assertEqual(base["missed"], [1768, 12159])
        self.assertEqual(base["negative"], [])
        self.assertEqual(
            (base["tightest_tick"], base["min_start_slack_ns"]), (24322, 8690163)
        )
        self.assertLess(result["2000000/4000000"]["targets"][-2]["return_slack_ns"], 0)
        delayed = result["500000/1000000/10000000"]
        self.assertEqual(delayed["targets"][-2]["frame"], 24315)
        self.assertGreater(delayed["targets"][-2]["start_slack_ns"], 58 * MS)
        self.assertEqual(delayed["tightest_tick"], 3540)
        self.assertIn(3540, result["500000/1000000/12000000"]["negative"])
        self.assertIn(3540, result["2000000/4000000/10000000"]["negative"])
