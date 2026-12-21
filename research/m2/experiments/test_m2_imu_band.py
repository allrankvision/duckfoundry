import cmath
import math
import subprocess
import tempfile
import unittest
from pathlib import Path

import m2_imu_band as band
import numpy as np


class Signal(unittest.TestCase):
    def test_frequency(self):
        for hz in (2, 6, 24.2, 37):
            p = band.pole(hz)
            h = (1 - p) / (1 - p * cmath.exp(-1j * math.tau * hz / 100))
            self.assertAlmostEqual(abs(h) ** 2, 0.5)
        for hz in (-1, 0, 50, 100, math.nan):
            with self.assertRaises(ValueError):
                band.pole(hz)

    def test_lead_latch(self):
        with tempfile.TemporaryDirectory() as tmp:
            exe = Path(tmp) / "test-lead"
            subprocess.run(
                [
                    "clang++",
                    "-std=c++17",
                    "-DM2_OFFLINE_REPLAY",
                    "-Wall",
                    "-Werror",
                    "-fsanitize=undefined",
                    "-fno-sanitize-recover=all",
                    str(Path(__file__).with_name("test_m2_imu_lead.cpp")),
                    "-o",
                    str(exe),
                ],
                check=True,
            )
            subprocess.run([exe], check=True)

    def test_clock(self):
        x = np.array([[1, 2, -3], [0, 0, 0], [0, 0, 0]])
        t = [2**32 - 5000, 0, 5000]
        out = band.filtered(t, x, 24.2, 0)
        np.testing.assert_allclose(out[-1], x[0] * band.pole(24.2), atol=1e-6)
        np.testing.assert_array_equal(band.filtered(t, x, None, 1), x[[0, 0, 1]])
        np.testing.assert_array_equal(band.filtered(t, x, None, 0), x)

    def test_faults(self):
        for pair in [[1, 1], [2, 1], [3, 20004]]:
            with self.assertRaises(ValueError):
                band.filtered(pair, np.zeros((2, 3)), 24.2, 0)
        with self.assertRaises(ValueError):
            band.filtered([5], [[0, 0, np.nan]], 24.2, 0)
        with self.assertRaises(ValueError):
            band.instrument("")

    def test_prefix(self):
        t = [10000 * i for i in range(8)]
        x = np.arange(24).reshape(8, 3)
        for lag in (0, 1):
            y = band.filtered(t, x, 24.2, lag)
            for i in range(1, 8):
                np.testing.assert_array_equal(
                    y[:i], band.filtered(t[:i], x[:i], 24.2, lag)
                )


@unittest.skipUnless((band.ROOT / "evidence.sha256").exists(), "needs local archives")
class Archive(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.events = list(band.review())

    def results(self, hz, delay):
        out = [r for r in self.events if (r["hz"], r["delay"]) == (hz, delay)]
        self.assertEqual(len(out), 6)
        self.assertEqual(sum(r["frames"] for r in out), 7472)
        return out

    def test_identity(self):
        rows = self.results(None, 0)
        self.assertEqual(
            [r["observed"] for r in rows], [None, None, None, 5431, 9454, None]
        )
        self.assertEqual(sum(len(r["events"]) for r in rows), 184)
        for r in rows:
            self.assertEqual(r["observed"], r["projected"])
            self.assertFalse(r["hidden"] or r["added"] or r["axes"])
            for e in r["events"]:
                last = e["last"]
                self.assertFalse(e["quiet_diffs"] or last["diff"] or last["fault"])
                self.assertEqual(last["phase"], last["next_phase"])
                self.assertEqual(last["fade"], last["next_fade"])

    def test_masked_interrupt(self):
        rows = self.results(24.2, 0)
        self.assertEqual(sum(r["original_fast"] for r in rows), 229)
        self.assertEqual(sum(len(r["hidden"]) for r in rows), 71)
        self.assertEqual(sum(len(r["added"]) for r in rows), 2)
        for r, seq in [(rows[2], 5387), (rows[5], 13407)]:
            (main,) = [
                e
                for e in r["events"]
                if e["first"]["mode"] == 1 and not e["first"]["reset"]
            ]
            end = main["last"]
            self.assertEqual(
                (
                    end["seq"],
                    end["diff"],
                    end["fade"],
                    end["next_fade"],
                    end["next_reject"],
                ),
                (seq, 0, 0, 1, 0),
            )
            self.assertIsNone(r["observed"])
            self.assertEqual(r["projected"], seq)

    def test_lead_only(self):
        for hz in (None, 24.2):
            for d in (0, 1):
                for r in self.results(hz, d):
                    for e in r["events"]:
                        if e["first"]["mode"] == 2:
                            self.assertEqual(e["quiet_diffs"], 0)
        rows = self.results(24.2, 0)
        axes = [
            tuple(
                a[k]
                for k in (
                    "seq",
                    "axis",
                    "previous",
                    "actual",
                    "alternative",
                    "following",
                )
            )
            for r in rows
            for a in r["axes"]
        ]
        self.assertEqual(
            axes, [(8791, 1, -69, -67, -69, -69), (8791, 6, 57, 59, 57, 57)]
        )
        self.assertEqual(
            sum(len({a["seq"] for a in r["axes"]}) for r in self.results(24.2, 1)), 5
        )
