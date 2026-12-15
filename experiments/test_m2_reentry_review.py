"""Offline only. Synthetic counters, no transport calls or devices."""

import json
import struct
import unittest
import zlib
from dataclasses import replace
from pathlib import Path

from m2_reentry_review import MASK, Observation, Window, review

DATA = Path(__file__).resolve().parents[1] / "datasets/hardware"


class Review(unittest.TestCase):
    def setUp(self):
        self.profiles = {1: (1500,) * 15, 2: (1750,) * 15}
        self.history = []
        for i in range(305):
            q = (1500 + i % 2,) * 15
            self.history.append(
                Observation(
                    (i - 72) & MASK,
                    (i * 10000 - 99000 - (i > 0) * 80) & MASK,
                    (i * 10000 - 102000) & MASK,
                    10000000 * i,
                    9 if i < 58 else 5 if i < 62 else 0,
                    0 if not i else 1,
                    True,
                    False,
                    q,
                )
            )
        self.now = 305 * 10000 - 102000
        self.window = Window(
            301 - 72,
            231 - 72,
            274 - 72,
            1,
            0,
            zlib.crc32(struct.pack("<15H", *self.profiles[1])),
        )

    def evaluate(self, history=None, window=None, now=None):
        return review(
            self.history if history is None else history,
            self.window if window is None else window,
            previous_confirmation=0,
            profiles=self.profiles,
            next_tick_us=self.now if now is None else now,
        )

    def test_two_rollovers_and_half_tick_rounding(self):
        d = self.evaluate()
        self.assertEqual((d["observations"], d["estimate_count"]), (71, 44))
        self.assertEqual(d["sample_span_us"], 3_009_920)
        self.assertEqual(d["source_age_us"], 40_000)
        self.assertFalse(d["hardware_clearance"])
        self.assertIsNone(d["physical_load"])

    def test_every_observation_counts(self):
        for k in range(len(self.history)):
            rows = self.history.copy()
            rows[k] = replace(rows[k], health_passed=False)
            with self.subTest(k=k), self.assertRaises(ValueError):
                self.evaluate(rows)

    def test_window_is_bound_to_the_correct_release(self):
        for field in (
            "source",
            "start",
            "end",
            "profile",
            "release_command",
            "checksum",
        ):
            altered = replace(self.window, **{field: getattr(self.window, field) + 1})
            with self.subTest(field=field), self.assertRaises(ValueError):
                self.evaluate(window=altered)
        with self.assertRaises(ValueError):
            self.evaluate(now=self.now + 10000)
        self.profiles[2] = (1522,) * 15
        with self.assertRaises(ValueError):
            self.evaluate()

    def test_boundaries_and_clock_integrity(self):
        for i, changes in [
            (10, {"seq": 0}),
            (7, {"phase": 8}),
            (5, {"enabled": True}),
            (0, {"command_seq": 1}),
            (302, {"encoders": (1512,) * 15}),
            (302, {"encoders": (1489,) * 15}),
            (290, {"encoders": (True,) * 15}),
            (30, {"received_ns": 1}),
            (40, {"imu_us": self.history[39].imu_us}),
            (
                301,
                {"imu_us": self.history[300].imu_us, "repeated_values_identical": True},
            ),
        ]:
            rows = self.history.copy()
            rows[i] = replace(rows[i], **changes)
            with self.subTest(i=i, changes=changes), self.assertRaises(ValueError):
                self.evaluate(rows)

    def test_imu_elapsed_alone_does_not_establish_three_seconds(self):
        self.history[0] = replace(
            self.history[0], sample_us=(self.history[0].sample_us + 10000) & MASK
        )
        with self.assertRaises(ValueError):
            self.evaluate()


class Aggregates(unittest.TestCase):
    def read(self, key):
        r = json.loads((DATA / (key + "-v1.json")).read_bytes())
        self.assertIs(r["hardware_clearance"], False)
        self.assertIs(r["real_acceptance"], False)
        return r

    def test_timing_cost_and_unresolved_stalls(self):
        s = self.read("release-scheduling")
        for p in s["regressions"].values():
            before, after = p["prior"], p["compat"]
            self.assertEqual(
                after["normal_release_ticks"] - before["normal_release_ticks"], 14
            )
            self.assertEqual(before["missing_axis_sweep"]["overruns"], 88)
            self.assertEqual(after["missing_axis_sweep"]["cases"], 116)
            self.assertEqual(after["missing_axis_sweep"]["overruns"], 0)
            self.assertEqual(after["observed_alarms"]["stored_and_locked"], 54)
            self.assertEqual(after["observed_alarms"]["overruns"], 0)
            self.assertGreater(after["event_work_us"]["stall"], s["mcu_tick_us"])
            self.assertGreater(after["gain_writes_with_any_torque_bit"]["stale"], 0)

    def test_geometry_tradeoff(self):
        data = self.read("support-clearance")
        e = data["scores"]["history"]["early"]
        self.assertEqual(
            [e[a]["delivered_partial"] for a in ("flat", "C", "hybrid")], [4013, 382, 9]
        )
        self.assertGreater(
            e["hybrid"]["delivered_rejected_full"], e["C"]["delivered_rejected_full"]
        )
        self.assertEqual(
            e["trunk_half"]["delivered_partial"], e["hybrid"]["delivered_partial"]
        )
        r = data["independent_archive"]["release"]["mirrored"]
        self.assertEqual(
            (r["windows"], r["insufficient"], r["hybrid_miss"], r["hybrid_reject"]),
            (24, 14, 0, 1),
        )
        self.assertFalse(data["independent_physical_load"])

    def test_status_budget(self):
        echo = self.read("echo-timing")
        self.assertEqual(echo["archived_passive"]["trusted_bounds"], 0)
        self.assertEqual(echo["tests"]["n_rejected"], 49)
        r = self.read("status-timing")["tiers"]
        self.assertEqual([s["upfront"] for s in r], [4, 4, 0, 0])
        self.assertEqual([s["with_50Hz_wait"] for s in r], [2, 0, 0, 0])
        self.assertEqual(
            [s["same_link_12ms_possible"] for s in r], [True, False, False, False]
        )

    def test_paired_series_and_stops(self):
        d = self.read("paired-reentry")
        grouped = d["groups"]
        self.assertEqual(sum(g["attempts"] for g in grouped.values()), 104)
        self.assertEqual(sum(sum(g["refused"].values()) for g in grouped.values()), 3)
        self.assertFalse(d["instrumentation"]["uses_real_status_rpc"])
        self.assertFalse(d["instrumentation"]["reset_between_rounds"])
        seen = set()
        count = 0
        for row in d["series"]:
            r = dict(zip(d["series_columns"], row, strict=True))
            key = (r["group"], r["case"])
            self.assertNotIn(key, seen)
            self.assertTrue(1 <= key[1] <= grouped[key[0]]["attempts"])
            seen.add(key)
            self.assertEqual((r["rounds"], r["joins"]), (5, 4))
            self.assertGreaterEqual(r["min_stand_ms"], 10000)
            self.assertEqual(r["descent_ms"], 6000)
            self.assertGreaterEqual(r["min_off_ms"], 3000)
            self.assertGreaterEqual(r["min_required_foot_fraction"], 0.9)
            self.assertLess(r["peak_work_us"], d["fixed_grid_us"])
            self.assertLessEqual(r["peak_hold_bound_us"], d["host_age_bound_us"])
            count += r["low_single_or_none"]
        self.assertGreater(count, 0)
        for name, g in grouped.items():
            self.assertEqual(g["completed"], sum(k == name for k, _ in seen))
            self.assertEqual(g["completed"] + sum(g["refused"].values()), g["attempts"])
            self.assertEqual(g["joins"], 4 * g["completed"])
            self.assertEqual(g["rounds"], 5 * g["completed"])
        review = d["checks"]["with_timing_and_scheduling"]
        self.assertEqual(review["frames"], sum(g["ticks"] for g in grouped.values()))
        self.assertEqual((review["finished"], review["joined"]), (101, 404))
        self.assertEqual(d["slow_counterexample"]["completed_rounds"], 0)
        self.assertGreater(d["checks"]["window_only"]["changed"], 0)

    def test_compile_scope(self):
        obj = self.read("reentry-compile")
        self.assertFalse(obj["device_access"])
        self.assertFalse(obj["runtime_stack_proven"])
        self.assertFalse(obj["normal_entry"]["linked_into_applications"])
        for application in obj["applications"].values():
            self.assertEqual(application["new_imports_against_reference"], 0)
            for key in ("text", "data"):
                self.assertLess(
                    application[key]["candidate_bytes"], obj["limits_bytes"][key]
                )
            self.assertGreater(application["unknown_or_recursive_callees"], 0)
