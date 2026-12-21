"""Offline synthetic boundary cases."""
import unittest

import m2_link_triage as triage


def screen(sent=4, queued=4, credit=4, size=262, peer=None):
    state = dict(queued=queued, sent=sent, credit=credit, window=4, size=size,
                 payload=256, acknowledged=21,
                 writable=256 * max(0, min(4, credit) - queued))
    return triage.capacity(state, peer or {})


class TestTriage(unittest.TestCase):
    def test_equal_room_different_bottlenecks(self):
        self.assertEqual(screen(sent=0)["space"], "needs_more_sent")
        self.assertEqual(screen(credit=1)["space"], "needs_credit_change")
        self.assertEqual(screen(size=1025)["space"], "exceeds_window")
        self.assertEqual(screen()["space"], "awaiting_ack")
        self.assertIsNone(screen()["router_ack"])
        self.assertEqual(triage.capacity(None, {})["space"], "unknown")

    def test_oldest_is_not_enough(self):
        first = dict(first_observed=22, through=22)
        second = dict(first_observed=23, through=25)
        peer = dict(sent_span=dict(acks=[first, second]))
        self.assertEqual(screen(peer=peer)["router_ack"], second)
        self.assertEqual(screen(peer=peer, size=256)["router_ack"], first)
        self.assertEqual(screen(sent=3, queued=3, size=256)["space"], "fits")
        self.assertEqual(screen(sent=3, queued=3)["target"], 22)
        self.assertEqual(screen(sent=1)["space"], "needs_more_sent")

    def test_ties(self):
        for interval in ((-5, -4), (-3, 2), (0, 3)):
            self.assertEqual(triage.position(interval, (-4, 0)), "unknown")
        self.assertEqual(triage.position((-6, -5), (-4, 0)), "before")
        self.assertEqual(triage.position((1, 7), (-4, 0)), "after")


if __name__ == "__main__":
    unittest.main()
