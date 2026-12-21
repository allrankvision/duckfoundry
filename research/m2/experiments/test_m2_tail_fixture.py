"""Offline tests against the archived serial link and synthetic capture records."""

import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import m2_stream_review as review
import m2_tail_cycle_review as cycle
import m2_tail_fixture
from m2_window_trace import replace

HERE = Path(__file__).resolve().parent
SOURCE = (
    HERE.parent
    / "runs/m2-controller-20261219-p0-rt02/probe01/sketch/libraries/Arduino_RouterBridge/src/seriallink"
)


class TailTests(unittest.TestCase):
    @unittest.skipUnless(SOURCE.is_dir(), "requires the local rt02 link archive")
    def test_link(self):
        with tempfile.TemporaryDirectory() as path:
            root = Path(path)
            lib = shutil.copytree(SOURCE, root / "seriallink")
            m2_tail_fixture.patch(root, replace)
            h = lib / "link.h"
            h.write_text(replace(h.read_text(), "private:", "public:"))
            exe = root / "test"
            subprocess.run(
                [
                    os.environ.get("CXX", "clang++"),
                    "-std=c++17",
                    "-fsanitize=address,undefined",
                    "-fno-sanitize-recover=all",
                    f"-I{lib}",
                    HERE / "m2_stream_tools/test_tail.cpp",
                    *sorted(lib.glob("*.cpp")),
                    "-o",
                    exe,
                ],
                check=True,
            )
            subprocess.run([exe], check=True, timeout=5)

    def test_full_tail_provenance(self):
        main = review.Attempt(1, 3034, 0, 1, 512, 2, 2, 8, 10, 0, 2, 1, 0, 262, 2)
        diag = main._replace(start=3, channel=10, room=0, queued=4, size=130, end=4)
        frames = [None] * 12 + [SimpleNamespace(size=256), SimpleNamespace(size=136)]

        def accept(a=diag, enabled=True, wire=frames):
            events = {"tail": [(3034, 1, 1)], "try": [main, a], "full_tail": [(1,)]}
            return review.full_tail_attempts(events, {"full_tail": enabled}, wire)

        self.assertEqual(accept(), {diag})
        for change in (
            {"credit": 3},
            {"sent": 4},
            {"seq": 3035},
            {"acknowledged": 9},
            {"channel": 0},
            {"size": 131},
            {"index": 2},
            {"start": 1},
        ):
            with self.subTest(change=change), self.assertRaises(ValueError):
                accept(diag._replace(**change))
        with self.assertRaises(ValueError):
            accept(enabled=False)
        with self.assertRaises(ValueError):
            accept(wire=frames[:-1])

    def test_open_policy_binding(self):
        header = {"tail_policy": "separate"}
        events = {"tail": [(3034, 1, 0)], "try": [], "no_open_tail": [(1,)]}
        self.assertFalse(review.full_tail_attempts(events, header, []))
        for changes, info in [
            ({"no_open_tail": []}, header),
            ({"tail": [(3034, 1, 1)]}, header),
            ({}, {"tail_policy": "always", "full_tail": True}),
            ({"full_tail": [(1,)]}, header | {"full_tail": True}),
            ({}, {"tail_policy": "pressure"}),
        ]:
            with self.assertRaises(ValueError):
                review.full_tail_attempts(events | changes, info, [])

    def test_rotating_schedule(self):
        rows = []
        for report in (149, 150):
            for index, order in enumerate(("spa", "pas", "asp"), 1):
                for case in ("baseline", "down"):
                    if report == 150 and case == "baseline":
                        continue
                    for rate in (1000000, 2000000):
                        for letter in order:
                            name = {"s": "separate", "p": "pressure", "a": "always"}[
                                letter
                            ]
                            key = (report, index, case, rate, name)
                            rows.append((key, len(rows) * 3 + 1, len(rows) * 3 + 2))
        cycle.check_schedule(rows)
        for invalid in (
            rows[:-1],
            rows[::-1],
            [rows[0], (rows[1][0], 2, 3), *rows[2:]],
        ):
            with self.assertRaises(ValueError):
                cycle.check_schedule(invalid)

    def test_state_timing(self):
        files = {
            "pace.log": (
                b"epoch,1000\nwire,to_cpp,0,0,0,0,1,0,0,4,1\n"
                b"wire,to_go,2000,2001,2002,2003,1,0,0,4,256\n"
                b"wire,to_go,2010,2011,2012,2013,1,1,0,4,136"
            ),
            "mcu.csv.ack": b"applied_count,0,1000",
            "host.bin": b"",
        }
        a = review.Attempt(2, 3034, 0, 1, 1024, 0, 0, 8, 0, 0, 0, 0, 0, 262, 3)
        data = {"handlers": [[3034, 1, 3100, 3150]]}
        events = {"tail": [(3034, 1, 1)], "tick": [(1, 3034, 1)]}
        tx = SimpleNamespace(
            outcome=review.host.SENT, source=3034, sample_us=1, rx_ns=3200, begin=3300
        )

        def check():
            return review.tail_timing(files, data, events, {(3034, 0): [a]}, 3034)

        with patch.object(review.host, "decode", return_value=[tx]):
            self.assertEqual(check()["sample_to_callback_ns"], 1100)
            self.assertEqual(check()["sample_to_send_ns"], 1300)
            tx.sample_us = 2
            with self.assertRaisesRegex(ValueError, "dispatch"):
                check()
            tx.sample_us = 1
            data["handlers"][0][2] = 3000
            with self.assertRaisesRegex(ValueError, "clocks"):
                check()
            events["tail"] = []
            with self.assertRaisesRegex(ValueError, "DATA pair"):
                check()

    def test_tail_trace(self):
        wire = "\n".join(
            f"wire,{direction},{i},{i},{i},{i},1,{seq},0,4,{size}"
            for i, (direction, seq, size) in enumerate(
                [("to_cpp", 0, 10), ("to_go", 0, 256), ("to_go", 1, 136)]
            )
        )
        events = {"tail": [(3033, 1, 1)], "try": [(1, 3033, 10) + (0,) * 12]}
        data = {
            "diagnostic_slot": 150,
            "tail_callbacks": [[3033, "d90b0000" + "00" * 104]],
            "handlers": [[3033, 1, 2, 3]],
            "aux": [[4, "duck_diagnostics", 108]],
        }
        self.assertEqual(review.review_tails(events, data, wire)["tail_shared"], 1)
        for e, d, w in [
            ({"tail": [(3033, 0, 1)]}, {}, wire),
            ({}, {"tail_callbacks": [[3033, "00" * 108]]}, wire),
            ({}, {"handlers": [[3033, 1, 2, 5]]}, wire),
            ({}, {}, wire.replace(",136", ",130")),
            ({}, {}, wire.replace(",256", ",255")),
        ]:
            with self.assertRaises(ValueError):
                review.review_tails(events | e, data | d, w)
