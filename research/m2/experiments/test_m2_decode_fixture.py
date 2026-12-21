"""Adversarial order checks for the isolated, synthetic command observer."""

import unittest
from types import SimpleNamespace as Row

from m2_decode_fixture import inspect, review_lead


class Decode(unittest.TestCase):
    def check(self, ready, decode, callback, take, size=98):
        events = [
            (1, ready, 1, 98, ready - 1),
            (2, decode, decode - 1, 98, 98),
            (3, callback, 1, 0, 80),
            (4, 100, 3001, size if ready < 100 < decode else 0, int(take == 3001)),
            (5, 102, 3001, int(take == 3001), int(take == 3001)),
            (4, 200, 3002, 0, int(take == 3002)),
            (5, 202, 3002, int(take == 3002), int(take == 3002)),
        ]
        events.sort(key=lambda r: r[1])
        raw = "".join(
            "decode," + ",".join(map(str, [n, *r])) + "\n" for n, r in enumerate(events)
        )
        takes = [
            Row(
                event=6 if i >= take else 4,
                tick=i,
                take_us=t,
                batch=int(take == i),
                accepted=int(take == i),
            )
            for i, t in [(3001, 101), (3002, 201)]
        ]
        frozen = {
            "takes": takes,
            "chosen": {5: takes[take - 3001]},
            "writes": [Row(event=5, seq=1, entry_us=callback + 1, rx_us=callback + 2)],
        }
        matches = [
            {
                "source": 3000,
                "command": 1,
                "mcu_order": 5,
                "tick": take,
                "overwritten": False,
            }
        ]
        return inspect(raw.encode(), [(callback + 2, 1, 4, 0)], frozen, matches)[0]

    def test_partition(self):
        self.assertEqual(self.check(20, 30, 40, 3001)["phase"], "taken")
        self.assertEqual(self.check(20, 130, 140, 3002)["phase"], "waiting")
        self.assertEqual(self.check(120, 130, 140, 3002)["phase"], "not_ready")

    def test_order_and_ambiguity(self):
        for args in [
            (20, 130, 140, 3002, 97),
            (120, 30, 40, 3001),
            (20, 30, 40, 3002),
            (120, 130, 140, 3001),
            (20, 130, 110, 3002),
        ]:
            with self.subTest(args=args), self.assertRaises(ValueError):
                self.check(*args)


class DispatchLead(unittest.TestCase):
    def test_start_and_gate(self):
        for lead in (0, 1, 12):
            events = {"tick": [(1, 117, 2)] + [(i, i, i + 1) for i in range(2999 - lead, 3064)]}
            data = {}
            if lead:
                data["dispatch_lead"] = lead
                events["dispatch_lead"] = [(lead, 117)]
            sent = [Row(source=n, sample_us=n + 1, gate=11, rx_ns=at)
                    for n, at in [(2999 - lead, 9), (3000, 10), (3002, 11)]]
            result = review_lead(data, events, sent)
            self.assertEqual(result["lead_sends"], 1)
            self.assertEqual(result["initial_gate_waits"], 1)
            with self.assertRaisesRegex(ValueError, "continuity"):
                review_lead(data, dict(events, dispatch_lead=[(lead, 118)]), sent)
            with self.assertRaisesRegex(ValueError, "source"):
                review_lead(data, events, [Row(source=3000, sample_us=3002)])
            del events["tick"][2]
            with self.assertRaisesRegex(ValueError, "continuity"):
                review_lead(data, events, sent)
