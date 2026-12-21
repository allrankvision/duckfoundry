"""Host-only multi-frame regression on the instrumented yaw01 excerpts."""

import subprocess
import tempfile
import unittest
from pathlib import Path

from m2_tx_observer import HERE, instrument
from m2_tx_trip import YAW


def run_stream(sanitize=False):
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp)
        (path / "pinned_trip.h").write_text(instrument())
        exe = path / "stream"
        flags = (
            ["-fsanitize=address,undefined", "-fno-sanitize-recover=all"]
            if sanitize
            else []
        )
        subprocess.run(
            [
                "clang++",
                "-std=c++17",
                "-DM2_OFFLINE_REPLAY",
                "-O1",
                *flags,
                "-I",
                tmp,
                HERE / "m2_tx_stream.cpp",
                "-o",
                exe,
            ],
            check=True,
        )
        return subprocess.check_output([exe], text=True, timeout=30)


class StreamObserver(unittest.TestCase):
    @unittest.skipUnless((YAW / "measured_seat_session.h").exists(), "archived yaw01")
    def test_reuse(self):
        rows = [list(map(int, s.split())) for s in run_stream().splitlines()]
        self.assertEqual(len(rows), 46)
        self.assertEqual(
            {(m, j) for _, m, j, *_ in rows},
            {(m, j) for m in [1, 2, 3] for j in range(15)} | {(0, 0)},
        )
        for i, (run, m, _, frames, pauses, why, mask) in enumerate(rows, 1):
            self.assertEqual(run, i)
            self.assertEqual((frames, pauses), (64, 128))
            self.assertEqual((why, mask), (51 if m else 57, [0, 32, 512, 544][m]))
