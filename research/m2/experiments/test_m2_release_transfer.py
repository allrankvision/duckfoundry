"""Offline tests only. Never infer physical support from position changes."""

import copy
import unittest

import m2_release_reference as ref
import m2_release_transfer as transfer
import numpy as np
from m2_release_axis import ANKLES, GROUPS, HIPS, POLICY_IDS, SplitPeak, Variation


class IndependentAxes(unittest.TestCase):
    def test_peak_and_no_peak_match_sources(self):
        for engagement in (False, True):
            for speed in (0.0, 0.01, 0.5):
                v = np.full(14, speed)
                model = SplitPeak(12)
                base = Variation(0, 0, conditional=True)
                full = Variation(0, 12, conditional=True)
                for obj in (model, base, full):
                    obj.unit = 0.001
                    obj.engaged = engagement
                a, b = base.friction(v), full.friction(v)
                np.testing.assert_array_equal(model.friction(v), b)
                model.select("neither")
                np.testing.assert_array_equal(model.friction(v), a)
                for scope, ids in GROUPS.items():
                    model.select(scope)
                    expected = a.copy()
                    for sid in ids:
                        i = POLICY_IDS.index(sid)
                        expected[i] = b[i]
                    np.testing.assert_array_equal(model.friction(v), expected)
                if not speed and engagement:
                    self.assertEqual(set(np.flatnonzero(a != b)), set(HIPS))

    def test_ankle_changes_stay_local(self):
        m = SplitPeak(12)
        m.unit = 0.001
        m.engaged = True
        v = np.zeros(14)
        base = m.friction(v)
        for mode in ("sliding", "zero"):
            m.select("both", mode)
            self.assertEqual(set(np.flatnonzero(m.friction(v) != base)), set(ANKLES))
        with self.assertRaises(ValueError):
            m.select("all")
        with self.assertRaises(ValueError):
            m.select("hip", "low")


class ArchiveOverlap(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not (transfer.archive.ROOT / "evidence.sha256").exists():
            raise unittest.SkipTest("requires local archives")
        cls.rows = transfer.windows()
        cls.good = [r for r in cls.rows if not r["excluded"]]
        cls.first = next(transfer.archived())

    def test_scope(self):
        self.assertEqual(len(self.good), 22)
        self.assertTrue(all(not any(r["pre_span"]) for r in self.good))
        (fault,) = [r for r in self.rows if r["excluded"] == "fault"]
        self.assertEqual((fault["name"], fault["stop_us"]), ("charge04", 60011))
        self.assertNotIn("delta", fault)
        self.assertFalse(any(r["hardware_clearance"] for r in self.rows))

    def test_gaps_and_reset(self):
        key, name, original = self.first
        for field, value in (
            ("epoch", 1),
            ("enabled", True),
            ("sample_us", 1),
            ("seq", 2),
            ("mask", 0),
        ):
            rows = copy.deepcopy(original)
            rows[24][field] = value
            with self.assertRaises(ValueError):
                transfer.extract(key, name, rows)
        with self.assertRaises(ValueError):
            transfer.extract(key, name, original[:-1])

    def test_no_future_leakage(self):
        key, name, rows = self.first
        modified = copy.deepcopy(rows)
        modified[28]["angles"][2] = 0.0
        a, b = [transfer.extract(key, name, data) for data in (rows, modified)]
        self.assertEqual((a["pre"], a["start"]), (b["pre"], b["start"]))
        self.assertNotEqual(a["delta"], b["delta"])
        train = [r for r in self.good if r["archive"] != key]
        linear = ref.predict(train, a["start"])
        np.testing.assert_array_equal(linear, ref.predict(train, b["start"]))
        with self.assertRaises(ValueError):
            list(ref.compare(train, train[:1]))
        with self.assertRaises(ValueError):
            ref.predict(train[:1], a["start"])

    def test_archives_kept_separate(self):
        folds = list(ref.folds(self.rows))
        self.assertEqual(len(folds), 44)
        for split in ("archive", "name"):
            ai = [r for r in folds if r["split"] == split]
            self.assertEqual(len({(r["name"], r["seq"]) for r in ai}), 22)
            gains = np.sum([np.less(r["linear"], r["static"]) for r in ai], axis=0)
            self.assertEqual([gains[0], gains[1], gains[-1]], [21, 11, 22])

    def test_frozen_prefix(self):
        r = self.good[0]
        trial = transfer.replay((r, "original", "raw", "slope"))
        self.assertEqual(len(trial), 4)
        self.assertTrue(all(t["quiet"] and not t["hardware_clearance"] for t in trial))
        self.assertEqual(len({t["gap_mm"] for t in trial}), 1)
        self.assertEqual(np.shape(trial[0]["rmse"]), (5, 6))
        self.assertEqual(np.shape(trial[0]["ticks"]), (24, 6))


class RecordedPanels(unittest.TestCase):
    root = transfer.archive.ROOT.parent / "m2-release-transfer-20261221"

    def load(self, name):
        import json

        path = self.root / (name + ".jsonl")
        if not path.exists():
            self.skipTest("local review data unavailable")
        return [json.loads(line) for line in path.read_text().splitlines()]

    def test_disjoint_fit(self):
        from m2_release_grid import review

        records = self.load("grid")
        with self.assertRaisesRegex(ValueError, "duplicate"):
            list(review(records[:1] * 2))
        with self.assertRaisesRegex(ValueError, "coverage"):
            list(review(records[:-1]))
        rows = list(review(records))
        self.assertEqual([r["size"] for r in rows], [16, 6, 16, 6])
        self.assertEqual(
            [r["selection"] for r in rows[:2]],
            [("three_quarters", 12, "knee"), ("half", 12, "knee")],
        )
        for r in records:
            if r["archive"] == "charged":
                r["rmse"] = np.zeros((5, 6)).tolist()
        changed = list(review(records))
        for i in (0, 2):
            self.assertEqual(rows[i]["selection"], changed[i]["selection"])

    def test_no_short_observation_credit(self):
        rows = self.load("ankle")
        self.assertEqual(len(rows), 192)
        truncated = [r for r in rows if len(r["fine"]["delta"]) < 21]
        self.assertEqual(len(truncated), 74)
        for r in truncated:
            self.assertEqual(r["stop"], "fault_12")
            self.assertFalse(
                any(
                    (
                        r["completed"],
                        r["verified"],
                        r["supported"],
                        r["fine"]["complete_200ms"],
                        r["hardware_clearance"],
                    )
                )
            )

    def test_preserve_counterexamples(self):
        rows = self.load("selected")
        self.assertEqual(len(rows), 48)
        for i in range(0, len(rows), 3):
            stock, a, b = rows[i : i + 3]
            self.assertEqual(
                [r["ankle"] for r in (stock, a, b)],
                ["nominal", "half", "three_quarters"],
            )
            for r in (a, b):
                for field in ("state", "edge_us", "start", "before", "seated"):
                    self.assertEqual(stock["fine"][field], r["fine"][field])
                self.assertFalse(r["supported"])
                self.assertFalse(r["hardware_clearance"])
                if r["fixed"]:
                    self.assertTrue(stock["supported"])
                    self.assertEqual(r["fine"]["delta"][-1][::5], [-34, 0])
