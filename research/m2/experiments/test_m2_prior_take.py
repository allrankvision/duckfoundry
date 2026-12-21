import unittest

from m2_historical_lineage import PINS, ROOT
from m2_prior_take import audit, bound, review


def frame(seq, sample, rx):
    return (seq, sample, 0, seq, 0, 100, *([0] * 10), rx, rx + 1)


class PriorTake(unittest.TestCase):
    def test_bound_and_lookahead(self):
        rows = [frame(1, 20, 10000000), frame(2, 500020, 499000000),
                frame(3, 500021, 499000001)]
        self.assertEqual(bound(rows, 0, 990), (4005000, 2))
        self.assertEqual(bound(rows, 0, 900), (10005000, 1))
        self.assertEqual(bound(rows, 2, 990), (499005001, 3))
        for rate in (True, 0, 1001):
            self.assertRaises(ValueError, bound, rows, 0, rate)
        self.assertRaises(ValueError, bound, rows[::-1], 0, 990)

    def test_inconsistent_publication_or_echo(self):
        rows = [frame(1, 100, 101), frame(2, 200, 200)]
        words = [0] * 18
        words[3:8] = [1, 1, 2, 2, 2]
        for begin in (101, 102, 201):
            tx = [(1, 1, 100, 0, 0, 101, 101), (2, 1, 100, 0, 0, begin, begin)]
            if begin == 102:
                self.assertEqual(review(rows, tx, words, [])["visible"], 1)
            else:
                with self.assertRaisesRegex(ValueError, "publication|echo"):
                    review(rows, tx, words, [])

    @unittest.skipUnless(all((ROOT / ("m2-controller-202612" + n) /
                              "probe01/info.json").exists() for n in PINS), "archives")
    def test_real_windows(self):
        reports = [audit(name) for name in PINS]
        self.assertEqual([r["gc_overlapping_commands"] for r in reports],
                         [[1496], [1474], [], []])
        events = [x for r in reports for x in r["expired"]]
        self.assertEqual(len(events), 19)
        direct = {x["tick"] for x in events if x["after_prior_rx_ns"] > 0}
        self.assertEqual(direct, {75610, 3540, 24322})
        for rate, extra in [("900", {3538}), ("990", {3538, 24675, 105571})]:
            self.assertEqual({x["tick"] for x in events
                              if x[rate]["dispatch_minus_upper_ns"] > 0}, direct | extra)
        item = next(x for x in events if x["tick"] == 3538)
        self.assertEqual(item["command"], 1474)
        self.assertEqual(item["900"]["dispatch_minus_upper_ns"], 7192837)
        self.assertEqual(item["gc_relative_to_dispatch_ns"], [[-44204223, -8098127]])
