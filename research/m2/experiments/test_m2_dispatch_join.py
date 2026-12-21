import tempfile
import unittest
from pathlib import Path

import m2_dispatch_join as j


def packet(seq, source):
    return j.COMMAND.pack(b"DQC1", seq, source, 0, 0, 0, 0, *([0.0] * 15)).hex()


def record(first, second):
    return {
        "case": "sample",
        "attempts": [
            {
                "attempt": i,
                "frame": i,
                "arrival_ns": i,
                "end_ns": i + 1,
                "packet": p,
                "result": r,
            }
            for i, (r, p) in enumerate((first, second), 1)
        ],
        "peer_packets": [p for r, p in (first, second) if r == "queued"],
    }


class Join(unittest.TestCase):
    def test_ambiguous_or_missing(self):
        a = ("queued", packet(1, 123))
        b = ("queued", packet(2, 456))
        self.assertRaises(ValueError, j.match, record(a, a))
        self.assertRaises(ValueError, j.match, record(("partial", a[1]), b))
        r = record(a, b)
        r["peer_packets"].reverse()
        self.assertRaises(ValueError, j.match, r)
        r["peer_packets"].pop()
        self.assertRaises(ValueError, j.match, r)

    def test_reused_exact_payload(self):
        p = packet(0, 42)
        ledger = j.match(record(("expired", p), ("queued", p)))
        self.assertEqual([a["peer"] for a in ledger], [False, True])


@unittest.skipUnless(j.SKETCH.exists(), "requires pinned rt02 archive")
class Native(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        d = tempfile.TemporaryDirectory()
        cls.addClassCleanup(d.cleanup)
        cls.exe = j.build(Path(d.name))

    def test_reused_number(self):
        r = j.run(
            self.exe,
            record(("replaced", packet(1, 10000)), ("queued", packet(1, 70000))),
        )
        self.assertEqual([x["separate"] for x in r["ledger"]], ["not_sent", "taken"])
        self.assertTrue(r["ledger"][0]["false_seq_match"])
        self.assertIsNone(r["separate"][-1]["picked"])
        self.assertEqual(r["separate"][-1]["age_us"], 10000)

    def test_overwrite_and_wrap(self):
        a, b = packet(0xFFFFFFFF, 0xFFFFE000), packet(0, 5000)
        r = j.run(self.exe, record(("queued", a), ("queued", b)))
        self.assertEqual([x["together"] for x in r["ledger"]], ["overwritten", "taken"])
        self.assertEqual(r["together"][0]["picked"], [0, 5000])
        rows = j.replay(self.exe, [(0xFFFFFFF0, [a]), (4, [])])
        self.assertEqual(rows[1]["age_us"], 20)

    def test_echo_does_not_prove_source_age(self):
        row = j.replay(self.exe, [(210000, [packet(7, 10000)])])[0]
        self.assertEqual(row["age_us"], 0)
        self.assertEqual(row["at"] - row["picked"][1], 200000)
