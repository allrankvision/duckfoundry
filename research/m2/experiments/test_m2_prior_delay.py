import csv
import io
import itertools
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

import m2_prior_delay as study
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
RT = ROOT / "runs/m2-controller-20261219-p0-rt02/probe01"


class Prior(unittest.TestCase):
    def test_voltage_anchors_exclude_skipped_report(self):
        def row(n):
            return {
                "mcu_seq": n,
                "mcu_sample_us": n,
                "enabled": False,
                "arming": False,
                "mode": "shadow",
                "watch": {
                    "voltage_seq": n,
                    "voltage_sample_us": n,
                    "rx_ns": n,
                    "voltage_rx_ns": n + 1,
                    "read_ns": n + 2,
                },
            }

        samples = {n: (n, n) for n in (3100, 3201)}
        rows = [row(n) for n in samples]
        self.assertEqual(study.phase(rows, samples, [3155]), 0)
        with self.assertRaisesRegex(ValueError, "ambiguous"):
            study.phase(rows, samples, [])
        rows[1]["watch"]["voltage_sample_us"] += 1
        with self.assertRaisesRegex(ValueError, "unpaired"):
            study.phase(rows, samples, [3155])

    def test_phase_after_loss(self):
        s = study.slots(np.array([157154, 157201, 157202, 157254, 157255]), [157155], 0)
        self.assertEqual(s[6].tolist(), [True, False, False, False, True])
        self.assertEqual(s[11].tolist(), [False, True, False, False, False])
        self.assertEqual(s[10].tolist(), [False, False, True, False, False])

    def test_work_crossing_both_boundaries(self):
        stamps = np.array([9000, 20000, 60000, 88000], dtype="i8")
        periods = np.array([[100, 10000], [18000, 54000], [54000, 98500]], dtype="i8")
        pad = study.PAD_NS
        oracle = [
            sum(max(0, min(r, b) + pad - max(l, a) + pad) for a, b in periods)
            for l, r in itertools.pairwise(stamps)
        ]
        self.assertEqual(study.covered(stamps, periods).tolist(), oracle)
        with self.assertRaisesRegex(ValueError, "unordered"):
            study.covered(stamps, periods[::-1])

    def test_disordered_callbacks(self):
        empty = np.empty((0, 2), dtype="i8")
        with self.assertRaisesRegex(ValueError, "disordered"):
            study.intervals(
                np.array([1, 2]), np.array([30, 40]), np.array([50, 60]), empty, empty
            )

    def test_frozen_runs(self):
        for suffix, label, total, blocked, diag in (
            ("rt", "rt01", 179998, 8, 6),
            ("rt02", "rt02", 179996, 7, 3),
        ):
            path = ROOT / f"runs/m2-controller-20261219-p0-{suffix}/probe01"
            if not path.is_dir():
                self.skipTest("local unloaded archives required")
            data = study.analyze(path, label)
            self.assertEqual(data["all"]["total"], total)
            self.assertEqual(data["all"]["first_blocked"], blocked)
            self.assertEqual(data["diagnostic"]["first_blocked"], diag)
            self.assertEqual(data["pair"]["total"], 1800)
            self.assertEqual(data["voltage_samples"], 60)
            self.assertFalse(data["hardware_clearance"] or data["router_time_known"])
            self.assertTrue(
                all(v["residual_lower_ns"] > 1_300_000 for v in data["events"])
            )
            if label == "rt02":
                (loss,) = [x for x in data["events"] if not x["recovered"]]
                self.assertEqual(
                    (loss["prior"], loss["target"], loss["channels_mod_100"]),
                    (157154, 157155, [6]),
                )
                self.assertEqual(loss["excess_ns"], 7209557)
                self.assertEqual(loss["residual_lower_ns"], 6312249)
                self.assertEqual(data["pair_accepted"], 1800)
                self.assertGreater(
                    data["largest_pair_control"]["excess_ns"], loss["excess_ns"]
                )
                self.assertEqual(data["largest_pair_control"]["target"], 6955)


class Split(unittest.TestCase):
    def test_link_credit(self):
        serial = RT / "sketch/libraries/Arduino_RouterBridge/src/seriallink"
        if not serial.is_dir() or not shutil.which("clang++"):
            self.skipTest("local transport archive and clang++ required")
        includes = []
        for name in ("MsgPack", "ArxContainer", "ArxTypeTraits", "DebugLog"):
            candidates = list(
                (ROOT / ".tools/unoq-bench-build/data/internal").glob(
                    f"{name}_*/{name}/{name}.h"
                )
            )
            if not candidates:
                self.skipTest("local Arduino headers required")
            self.assertEqual(len(candidates), 1)
            includes.extend(["-I", candidates[0].parent])
        with tempfile.TemporaryDirectory() as folder:
            binary = Path(folder) / "split"
            subprocess.run(
                [
                    "clang++",
                    "-std=c++17",
                    *includes,
                    "-I",
                    serial,
                    Path(__file__).with_name("m2_pair_split.cpp"),
                    *(
                        serial / f"{name}.cpp"
                        for name in ("link", "cobs", "frame", "crc32")
                    ),
                    "-o",
                    binary,
                ],
                check=True,
            )
            rows = list(
                csv.DictReader(
                    io.StringIO(subprocess.check_output([binary], text=True))
                )
            )
        self.assertEqual(len(rows), 78)
        results = {}
        for row in rows:
            cut, n, wire, ack, drain, room, accepted = map(int, row.values())
            widths = {262: [256, 6, 256, 7], 269: [256, 13, 256], 512: [256, 256, 13]}[
                cut
            ]
            self.assertEqual(n, len(widths))
            pending = max(0, sum(widths[:ack]) - drain)
            credit = (1024 - pending) // 256
            self.assertEqual(room, 256 * max(0, credit - (n - ack)))
            self.assertEqual(accepted, room >= 262)
            results[cut, ack, drain] = room, wire
        self.assertEqual(len(results), 78)
        self.assertEqual(results[262, 1, 256][0], 256)
        self.assertEqual(results[269, 1, 256][0], 512)
        self.assertEqual(results[269, 1, 0][0], 256)
        self.assertEqual(results[269, 0, 0][0], 256)
        self.assertEqual(results[269, 0, 0][1] - results[262, 0, 0][1], 7)
