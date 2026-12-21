"""Reproducibility checks for the exact staged query candidate and lock timeline."""
import unittest
from unittest.mock import patch

import m2_lease_timing as bench


class LeaseTiming(unittest.TestCase):
    def test_only_one_change(self):
        full, lite = (bench.sources(name) for name in ("full", "lite"))
        self.assertEqual(full.keys(), lite.keys())
        self.assertEqual([n for n in full if full[n] != lite[n]], [bench.build.ACCESS])
        with patch.object(bench, "LITE", "0"*64), self.assertRaises(ValueError):
            bench.sources("lite")
        with self.assertRaises(ValueError):
            bench.sources("warm")

    def test_counterbalanced(self):
        for seq in zip(*bench.ORDER):
            self.assertEqual(seq.count("lite"), 2)
            self.assertEqual(seq.count("full"), 2)

    def test_overlap_is_bounded_by_holds(self):
        locks = [("policy50", 0, 1, 11), ("voice-motion-lease", 8, 11, 15),
                 ("MainThread", 9, 18, 20), ("MainThread", 21, 40, 42)]
        r = bench.overlap(locks, 9, 22)
        self.assertEqual(r["intersected"], 1)
        self.assertEqual(r["overlap_ns"], {"policy50": 2, "voice-motion-lease": 4})
        self.assertEqual(r["worst"]["entry_ns"], 19)
        self.assertEqual(r["worst"]["overlap_ns"], {})
        self.assertEqual(bench.overlap(locks, 9, 21)["count"], 1)
        with self.assertRaises(ValueError):
            bench.overlap(locks, 22, 43)
