"""Offline revocation ordering and continuity of simulated seat evidence."""

import csv
import json
import os
import tempfile
import unittest
from pathlib import Path

import m2_pair_exit as gate

FW = os.getenv("M2_SUPERVISOR_FW")
ROOT = Path(__file__).resolve().parents[1] / "runs/m2-pair-cycle-20261221"


@unittest.skipUnless(FW and gate.tail.boundary.DATA.is_dir(), "requires pinned gate")
class Gate(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.exe = gate.tail.compile_gate(
            Path(tmp.name), Path(FW), Path(gate.__file__).with_suffix(".cpp")
        )

    @staticmethod
    def rows(initial, gap=8):
        command = 0
        data = []
        for i in range(64):
            stamp = 120000 + i * 10000
            new = i == 0 or i >= gap
            command += int(new)
            source = stamp - (initial if not i else 10000)
            data.append(
                (3000 + i, stamp, stamp, command if new else 0, source if new else 0)
            )
        return data

    def test_trip_and_priority(self):
        for age in (15000, 15001, 20000):
            rows = self.rows(age)
            out = gate.replay(self.exe, {"long": (rows, 3006)})
            self.assertEqual([r["revoked"] for r in out], [3, 3, 3, 3, 6, 3, 2, 7])
            self.assertEqual([r["hard"] for r in out], [9, 9, 9, 3, 6, 10, 9, 7])
            self.assertTrue(all(r["later"] == 56 for r in out))
            self.assertEqual(out[0]["age_us"], 60000 + age)
            self.assertEqual(out[1]["age_us"], 75000)
            self.assertEqual(out[2]["blocked"], 1)
            self.assertEqual(out[3]["commit"], 1)

    def test_one_microsecond_before(self):
        out = gate.replay(self.exe, {"short": (self.rows(14999, 6), 0)})
        self.assertEqual([r["trip"] for r in out], [0, 0])

    def test_wrong_old_evidence(self):
        for record in (
            "0 3006 180000 80000 60000 2 3 9 56 0 0",
            "0 3006 180000 80000 60000 1 3 9 55 0 0",
            "0 3006 180000 80000 60000 1 3 9 56 0 1",
        ):
            with self.assertRaises(ValueError):
                gate.verify(self.rows(20000), 3006, 0, record)

    @unittest.skipUnless((ROOT / "all.csv").is_file(), "requires local pair batch")
    def test_saved_pair(self):
        folder = ROOT / "even65/1-original/1000000-down"
        events = list(csv.reader((folder / "mcu.csv").read_text().splitlines()))
        frozen = gate.tail.consume.decode(
            json.loads((folder / "blocks.json").read_bytes())[2]
        )
        rows, first, count = gate.timing(events, frozen)
        self.assertEqual((first, count), (3038, 3))
        self.assertEqual(
            gate.replay(self.exe, {"captured": (rows, first)})[0]["later"], 14
        )
        event = next(r for r in events if r[0] == "tick" and r[2] == "3039")
        event[7] = str(int(event[7]) + 1)
        with self.assertRaisesRegex(ValueError, "identity"):
            gate.timing(events, frozen)
