import threading
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

import m2_export_probe as probe


class ExportTest(unittest.TestCase):
    def test_wrong_archive(self):
        with TemporaryDirectory() as d:
            p = Path(d) / "bad"
            p.write_bytes(b"no")
            with self.assertRaises(ValueError):
                probe.pinned(p, "0" * 64)

    def test_phases(self):
        ms = probe.MS

        def stages(start):
            return {
                k: (start + i) * ms
                for i, k in enumerate(
                    (
                        "request",
                        "locked",
                        "released",
                        "project",
                        "encode",
                        "encoded",
                        "done",
                    )
                )
            }

        rows = [(i * ms, i * ms, i * ms) for i in range(70) if i not in (1, 2, 6, 7, 8)]
        rows[0] = (0, 0, 2 * ms)
        rows[3] = (5 * ms, 8 * ms, 8 * ms)
        t = {
            "rows": rows,
            "begin": 0,
            "end": 10 * ms,
            "middle": stages(1),
            "last": stages(10),
        }
        result = probe.measures(t)
        self.assertEqual(result["window"], [3, 2])
        self.assertEqual(result["overlap_ms"], 1)
        self.assertEqual(result["final"], [0, 0])
        for patch in (
            {"rows": rows[:-60]},
            {"middle": stages(4)},
            {"last": stages(9)},
            {"rows": rows[::-1]},
        ):
            with self.assertRaises(ValueError):
                probe.measures(t | patch)

    @unittest.skipUnless(
        (
            probe.ROOT / "m2-goal-p0return-20261220/stock/baseline/windows.jsonl"
        ).exists(),
        "local archive",
    )
    def test_archived_export_and_guard(self):
        code, snaps = probe.archive()
        for snap in snaps:
            run = probe.exporter(code, snap, threading.RLock())
            self.assertEqual(run()[0], probe.compact(snap))
            snap["raw"]["enabled"] = True
            with self.assertRaises(ValueError):
                run()
