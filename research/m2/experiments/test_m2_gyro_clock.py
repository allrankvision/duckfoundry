import json
import unittest
from pathlib import Path

import numpy as np

from m2_gyro_clock import analyze, clocks, compare, residuals, read, PIN

ARCHIVE = Path("runs/m2-goal-p1axes-20261220/axes102/data.json")


class ClockTests(unittest.TestCase):
    def test_exact_uniform_alias(self):
        t = np.arange(100)*10000
        y = 4 + np.sin(2*np.pi*27*t/1e6 + .41)
        scores = residuals(t, y)
        self.assertLess(max(scores["hz27"], scores["hz73"]), 1e-10)
        summary = compare([scores], "hz27", "hz73")
        self.assertEqual((summary["prefer_low"], summary["prefer_high"]), (0, 0))

    def test_uneven_read_times(self):
        t = 10000000 + np.arange(100)*10000 + (np.arange(100) % 7)*150
        c = clocks(t)
        for phase in (0, .7, 1.3, -1.4):
            y = np.cos(2*np.pi*27*(t-t[0])/1e6 + phase)
            a = residuals(t, y)
            b = residuals(c["paired73"], y)
            self.assertLess(a["hz27"], 1e-10)
            self.assertGreater(a["hz73"], 0.01)
            self.assertLess(b["hz73"], 1e-10)
            self.assertGreater(b["hz27"], 0.01)
        self.assertAlmostEqual(np.ptp(t-c["paired73"]), 900*100/73)

    def test_bad_input(self):
        t = np.arange(100)*10000
        for v in (t[::-1], t*0, t-1, t[:99], t.astype(float), t*3):
            with self.assertRaises(ValueError):
                clocks(v)
        for signal in (np.ones(100), np.full(100, np.nan)):
            with self.assertRaises(ValueError):
                residuals(t, signal)
        with self.assertRaises(ValueError):
            analyze("p301", [])

    @unittest.skipUnless(ARCHIVE.exists(), "requires pinned historical holds")
    def test_archived_holds(self):
        data = json.loads(read(ARCHIVE, PIN))
        self.assertEqual(len(data), 14)
        stats = []
        for name, rows in data:
            report = analyze(name, rows)
            self.assertFalse(report["hardware_clearance"])
            stats.append(report["stats"])
        for metric, flips in (("pair", 14), ("bands", 13)):
            self.assertEqual(sum(s["read"][metric]["delta"]*s["mirror"][metric]["delta"] < 0
                                 for s in stats), flips)
            for s in stats:
                self.assertAlmostEqual(s["uniform"][metric]["delta"], 0)
