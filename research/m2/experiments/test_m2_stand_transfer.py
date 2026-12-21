"""Offline replication of the original ankle / yaw screen on separate holds."""

import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

from m2_settling import ROOT, counts, read, sample
from m2_stand_precursors import axes, records, summarize

BATCH = ROOT.parent / "m2-adaptive-20261218" / "powered"
PINS = {
    "charge10": (
        "d89f10c37201fb1d244c8c2d1bc2ef8fb49b0939c302f311729dadf98b70d517",
        "6cb44a36ca83124c43a37dc77b8b6ee97e775eb69466c321fb38a37dc565aa3e",
        2828,
    ),
    "charge12": (
        "b979828acbe4eb4dc718b34e5d2974258115221f5721bb00e487bbd4ec3be113",
        "ae9aa7a61cf44fe992deb3efa2233b5d3c9664c78029934a67b006c975dd3467",
        2828,
    ),
    "charge15": (
        "c1316d7dd015d63fb7f56ad06d1339183fad9bb7dafa54a7c6b96a70321f731d",
        "c225f1ed54a0c6306f6a28409b4f421a98e6ab08cc4e033fb3d56dabe3989f20",
        2833,
    ),
}


def replay(name, folder):
    data, source, end = PINS[name]
    root = BATCH / name
    rows = json.loads(read(root / "trace.json", data))["rows"]
    code = read(root / "sketch/measured_seat_session.h", source).decode()
    (folder / "session.h").write_text("\n".join(code.splitlines()[195:end]))
    exe = folder / "audit"
    subprocess.run(
        [
            os.getenv("CXX", "c++"),
            "-std=c++17",
            "-DM2_OFFLINE_REPLAY",
            "-I",
            folder,
            Path(__file__).with_name("m2_stand_deadline.cpp"),
            "-o",
            exe,
        ],
        check=True,
    )
    payload = "".join(
        sample(r) + f" {int(r['enabled'])} {int(not r['enabled'] and n['enabled'])}\n"
        for r, n in zip(rows, rows[1:] + rows[-1:], strict=True)
    )
    lines = subprocess.check_output([exe], input=payload, text=True).splitlines()
    return rows, lines


@unittest.skipUnless(BATCH.exists(), "needs local charge recordings")
class Transfer(unittest.TestCase):
    def test_frozen_screen(self):
        cycles = []
        total = 0
        with tempfile.TemporaryDirectory() as folder:
            for name in PINS:
                rows, lines = replay(name, Path(folder))
                current = None
                for i, (r, line) in enumerate(zip(rows, lines, strict=True)):
                    values = line.split()
                    seq, phase, error, held = map(int, values[:4])
                    self.assertEqual(r["seq"], seq)
                    self.assertEqual(r["posture_status"] == 258, phase == 6)
                    if phase != 6:
                        if current:
                            current["series"] = records(current, rows)
                            cycles.append(current)
                            current = None
                        continue
                    total += 1
                    self.assertEqual((error, values[16]), (0, "1"))
                    self.assertEqual(
                        counts(rows[i + 1]["targets"], 4095 / 360, 15),
                        list(map(int, values[17:])),
                    )
                    if current is None:
                        current = {"name": name, "start": seq}
                    if int(values[8]):
                        current.setdefault("fade", [seq, held])
                self.assertIsNone(current)
        trials = summarize(cycles)
        self.assertEqual(total, 9611)
        self.assertEqual(
            [len(t["crossings"]) for t in trials], [0, 0, 3, 0, 0, 1, 0, 3]
        )
        self.assertEqual(
            sum(sum(n for n, _ in t["stats"].values()) for t in trials), 7358
        )
        self.assertEqual(
            [sum(t["flags"][20000][j] for t in trials) for j in (0, 1)], [46, 0]
        )
        events = [w for t in trials for w in t["crossings"]]
        self.assertEqual(sum(bool(axes(w, "targets")) for w in events), 6)
