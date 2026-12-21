import unittest
from types import SimpleNamespace as NS

import m2_host_timing as host
from m2_notify_overlap import overlaps


def tx(cmd, start, end, outcome=host.SENT):
    return NS(kind=host.TX, outcome=outcome, command=cmd, begin=start, end=end)


def rx(n, attempt, acquired):
    return NS(
        kind=host.RX,
        outcome=host.PUBLISHED,
        source=n,
        requested=attempt - 1,
        attempt=attempt,
        acquired=acquired,
        point=acquired + 2,
    )


class NotifyTest(unittest.TestCase):
    def test_nonadjacent_crossing(self):
        records = [
            tx(1, 1, 5),
            tx(2, 7, 10),
            tx(3, 11, 13),
            tx(4, 0, 0, host.REJECTED),
            rx(35, 9, 17),
        ]
        (result,) = overlaps(records)
        self.assertEqual(result["commands"], [[2, 1], [3, 2]])
        self.assertEqual(result["send_overlap_ns"], 3)
        self.assertEqual(result["acquisition_ns"], 8)
        self.assertEqual(result["inside_ns"], 2)
        self.assertEqual(result["before_attempt_ns"], 1)

    def test_boundary_not_wait(self):
        records = [tx(1, 1, 7), rx(10, 7, 20), tx(2, 24, 25), rx(11, 26, 27)]
        self.assertEqual([r["send_overlap_ns"] for r in overlaps(records)], [0, 0])
