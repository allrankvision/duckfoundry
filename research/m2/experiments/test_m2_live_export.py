"""Trace body, clock, and first-fault invariants. No device path."""

import os
import tempfile
import unittest
from pathlib import Path

import m2_export_exit as gate
import m2_live_export as export
import m2_live_export_review as review
from m2_trace_ring import pack


def tick(i):
    return pack(
        {"kind": "tick", "cycle": i, "ns": i * 10, "mode": "shadow", "epoch": 0}
    )


class Bodies(unittest.TestCase):
    def test_original_and_packed_match(self):
        rows = tuple(tick(i) for i in range(129))
        baseline = export.consume([export.unpack(x) for x in rows], "original", None)
        for mode in ("bulk", "sliced"):
            self.assertEqual(export.consume(rows, mode, None), baseline)

    def test_bad_output_cannot_be_accepted(self):
        with self.assertRaises(ValueError):
            export.consume([{"value": float("nan")}], "original", None)
        with self.assertRaisesRegex(ValueError, "reader mode"):
            export.consume([], "idle", None)

    def test_chunk_boundaries(self):
        for size in (0, 1, 63, 64, 65, 129):
            rows = tuple(tick(i) for i in range(size))
            self.assertEqual(export.encode(rows), export.encode(rows, 64))
        with self.assertRaises(ValueError):
            export.encode((), 0)

    def test_mixed_rows(self):
        rows = (tick(3), {"unknown": "样本", "angles": [-0.0]}, tick(4))
        self.assertEqual(export.encode(rows), export.encode(rows, 2))
        with self.assertRaisesRegex(ValueError, "unpacked"):
            export.consume(rows * 2000, "process", None)

    def test_incomplete(self):
        for raw in (b"", b"\xff", tick(1)[:-1], tick(0) * (export.CAPACITY + 1)):
            with self.assertRaises(ValueError):
                export.restore(raw)

    def test_worker_reuse(self):
        with export.sink("process") as p:
            for i in (1, 2):
                rows = (tick(i),) * export.CAPACITY
                self.assertEqual(
                    export.consume(rows, "process", p),
                    export.digest(export.encode(rows)),
                )
        self.assertEqual(p.returncode, 0)


class Timing(unittest.TestCase):
    def test_old_source_and_coincident_replacement(self):
        at = review.TTL + 100
        ticks = [(10, 100, 0), (11, 200, 1), (12, at, 2)]
        result = review.picks(
            ticks, [(1, 10, 110), (2, 11, at)], {10: (10, 100), 11: (11, 200)}, False
        )
        self.assertEqual(result["overdue"], [(review.TTL, 12, 10, 1)])

    def test_late_tick_hides_late_arrival(self):
        source = {3: (3, 100)}
        commands = [(1, 3, 150)]
        real = review.picks([(3, 100, 0), (4, 160, 1)], commands, source, False)
        replay = review.picks([(3, 100, 0), (4, 130, 0)], commands, source, True)
        self.assertIsNone(replay["worst"])
        self.assertEqual(real["worst"][0], 60)

    def test_source_overwrite_and_final(self):
        ticks = [(i, i * 10, 0) for i in range(1, 23)] + [(23, 230, 2)]
        found = review.picks(
            ticks,
            [(1, 21, 225), (2, 22, 228), (3, 23, 239)],
            {n: (n, n * 10) for n in (21, 22, 23)},
            False,
        )
        self.assertEqual(found["eligible"], 2)
        self.assertEqual(found["missed"], [21])

    def test_wrong_provider(self):
        with self.assertRaisesRegex(ValueError, "pick mismatch"):
            review.picks([(10, 100, 1)], [], {}, False)

    def test_request_evidence(self):
        origin = 400
        calls = []
        for i in range(export.REQUESTS):
            t = origin + (i * export.INTERVAL + 2) * review.NS + (i % 4) * 2000000
            calls.append([t, t, t, t, t, t + 1, 1, 100, "a" * 64])
        data = {
            "takes": [[1, origin, 0]] * export.FIRST + [[2, t + 2, 0]],
            "roles": {"control": 3},
            "rx": [[1] * 9],
            "storage_probe": {"export": {"mode": "bulk", "tid": 4, "reads": calls}},
        }
        self.assertIs(review.verify_reads(data, "bulk"), calls)
        calls[-1][-1] = "changed"
        with self.assertRaisesRegex(ValueError, "JSON evidence"):
            review.verify_reads(data, "bulk")
        calls[-1][-1] = "a" * 64
        calls[-1][0] += 1
        with self.assertRaisesRegex(ValueError, "export time"):
            review.verify_reads(data, "bulk")


class Protection(unittest.TestCase):
    def test_local_before_expiry(self):
        self.assertEqual(gate.reference([(1, 2, 1, 1), (2, 75001, 2, 75000)])[2], 7)

    def test_frozen_source(self):
        data = {
            "inputs": [
                (1, 1000, 1000, None),
                (2, 2000, 5000, None),
                (3, 3000, 6000, None),
            ],
            "rx": [[1, 11], [2, 12], [3, 13]],
            "takes": [(1, 1000, 0), (2, 5000, 1), (3, 6000, 1)],
            "arrivals": [(1, 11, 4000)],
        }
        self.assertEqual(gate.inputs(data, False)[1], (2, 5, 1, 1))
        self.assertFalse(any(row[2] for row in gate.inputs(data, True)))
        data["takes"][1] = (2, 5000, 0)
        with self.assertRaisesRegex(ValueError, "wrong echo"):
            gate.inputs(data, False)

    @unittest.skipUnless(os.getenv("M2_SUPERVISOR_FW"), "private offline gate headers")
    def test_gate_and_latched_recovery(self):
        rows = [
            (1, 2, 1, 1),
            (2, 20002, 0, 0),
            (3, 40002, 0, 0),
            (4, 60002, 0, 0),
            (5, 75001, 2, 75000),
            (6, 80001, 3, 80000),
        ]
        cases = {
            "expiry": rows,
            "local": [rows[0], rows[4], rows[5]],
            "gap": [rows[0], (2, 500, 3, 499)],
            "fresh": rows[:4] + [(5, 75000, 2, 74999)],
        }
        with tempfile.TemporaryDirectory() as tmp:
            binary = gate.m2_tail_exit.compile_gate(
                Path(tmp),
                Path(os.environ["M2_SUPERVISOR_FW"]),
                Path(gate.__file__).with_suffix(".cpp"),
            )
            results = gate.run(binary, cases)
        self.assertEqual(
            [r["why"] for r in results.values()],
            ["expired", "local", "invalid", "none"],
        )
        self.assertEqual(results["expiry"]["later_rejected"], 1)
        self.assertTrue(all(not r["hardware_clearance"] for r in results.values()))
