"""Consistency tests for aggregate-only, non-authorizing diagnostic records."""

import json
import unittest
from collections import defaultdict
from pathlib import Path

DATA = Path(__file__).resolve().parents[1] / "datasets/hardware"


class Records(unittest.TestCase):
    def read(self, name):
        data = json.loads((DATA / (name + "-v1.json")).read_bytes())
        self.assertIs(data["hardware_clearance"], False)
        self.assertIs(data["real_acceptance"], False)
        return data

    def test_all_cycles_and_rejections(self):
        report = self.read("low-alignment")
        raw = self.read("low-alignment-rounds")
        groups = defaultdict(list)
        for item in raw["rows"]:
            r = dict(zip(raw["columns"], item, strict=True))
            groups[r["group"]].append(r)
            self.assertGreaterEqual(r["first_lower_source_hold_ms"], 10_000)
            self.assertGreaterEqual(r["powered_seat_ms"], 3_000)
            self.assertGreaterEqual(r["off_ms"], 3_000)
            self.assertGreaterEqual(r["minimum_required_foot_fraction"], 0.9)
        self.assertEqual(set(groups), set(report["groups"]))
        for label, rows in groups.items():
            result = report["groups"][label]
            self.assertEqual(result["cycles"], len(rows))
            self.assertEqual(result["confirmed"], len(rows))
            self.assertEqual(
                [(r["series"], r["round"]) for r in rows],
                [(j + 1, i + 1) for j in range(result["completed"]) for i in range(5)],
            )
            self.assertEqual(
                min(r["stand_ms"] for r in rows), result["minima_ms"]["stand_ms"]
            )
            self.assertEqual(
                max(r["peak_descent_mm_s"] for r in rows), result["vertical_peak_mm_s"]
            )
            self.assertEqual(
                min(r["minimum_required_foot_fraction"] for r in rows),
                result["min_required_qualified_load"],
            )
            omitted = sum(
                n for k, n in report["not_started"].items() if k.split(":")[0] == label
            )
            self.assertEqual(result["completed"] + omitted, report["inputs"][label])
        self.assertEqual(
            sum(
                len(groups[k])
                for k in ["nominal", "matched_stress", "additional_stress"]
            ),
            report["primary"]["cycles"],
        )

    def test_counterexamples_survive_aggregation(self):
        runs = self.read("low-alignment")["new_comparison"]
        self.assertEqual(len(runs), 4)
        self.assertTrue(
            all(
                m["base"]["minimum_prefix_load"] < m["low"]["minimum_prefix_load"]
                for m in runs
            )
        )
        self.assertEqual(
            sum(m["base"]["tilt_max"] < m["low"]["tilt_max"] for m in runs), 2
        )
        self.assertTrue(any(m["base"]["max_extra"] > 0 for m in runs))

    def test_unpowered_interval_is_not_the_whole_session(self):
        d = self.read("unpowered-clock")
        s = d["window"]
        self.assertEqual(
            sum(d["clock_diagnostic"]["elapsed_time_rows"].values()), s["frames"]
        )
        self.assertEqual(
            d["clock_diagnostic"]["elapsed_time_rows"]["repeated"], s["reused_imu"]
        )
        self.assertEqual(s["missing_sequence_numbers"], 0)
        g = d["later_gap"]
        self.assertEqual(g["post_counter"] - g["pre_counter"], g["missing"])
        self.assertGreater(g["missing"], 0)
        self.assertFalse(d["voltage_pass"])
        self.assertLess(max(d["snapshot"]["range_V"]), d["required_minimum_V"])
        self.assertFalse(s["transport_bound_known"])
        self.assertEqual(s["load"], "unknown")
        self.assertIsNone(d["root_cause"])

    def test_stop_race_and_transport_remain_distinct(self):
        d = self.read("release-queue")
        self.assertEqual(d["pre_enable_stop_overwritten_on_ticks"], [8, 0])
        self.assertEqual(d["active_stop_off_delay_ticks"], [8, 0])
        self.assertGreater(d["post_read_candidate_delay_ticks"], 0)
        self.assertTrue(d["fresh_opener_and_old_active_intent_can_be_identical"])
        self.assertFalse(d["replay_across_boot_prevented"])
        self.assertTrue(d["host_handoff"]["unresolved"])

    def test_only_observed_alarms_are_in_latch_totals(self):
        d = self.read("alarm-retention")
        self.assertTrue(d["application_lifetime_only"])
        self.assertFalse(d["causal_attribution"])
        for p in d["programs"].values():
            self.assertGreater(
                p["baseline"]["re_enable_or_first_on_after_event_with_off"], 0
            )
            candidate = p["latched"]
            self.assertEqual(candidate["re_enable_or_first_on_after_event_with_off"], 0)
            self.assertEqual(candidate["stop_miss"], 0)
            self.assertEqual(candidate["locked_end"], candidate["trials"])
            self.assertEqual(
                candidate["trials"],
                sum(v["alarm_sticky_mask"] for v in p["by_injection"].values()),
            )
            self.assertEqual(p["single_omission_either_build"]["alarm_sticky_mask"], 0)
            self.assertEqual(
                bool(p["by_injection"]["data"]["alarm_sticky_mask"]),
                p["reads_status_byte"],
            )
        extended = d["programs"]["c12"]
        self.assertEqual(extended["latched"]["trials"], 1440)
        self.assertEqual(extended["latched"]["loaded_at_event"], 900)
        self.assertEqual(
            extended["single_omission_either_build"]["overrun_nonzero"], 120
        )

    def test_stop_broadcasts_do_not_prove_torque_release(self):
        programs = self.read("alarm-retention")["programs"]
        self.assertEqual(set(programs), {"c12", "paired", "default"})
        for name, variant in programs.items():
            loss = variant["all_stop_broadcasts_lost"]
            self.assertFalse(loss["physical_torque_measured"])
            self.assertEqual(loss["ticks_sending_stop"], 302)
            self.assertEqual(loss["axes_still_enabled"], 15)
            self.assertEqual(loss["new_enable_commands"], 0)
            self.assertEqual(
                loss["gain_writes_while_enabled"], 0 if name == "c12" else 14
            )

    def test_register_confirmation_uses_separate_bus_truth(self):
        data = self.read("release-readback")
        self.assertFalse(data["physical_off_confirmed"])
        for label in ("default", "paired"):
            variant = data[label]
            before, after = variant["prior"], variant["guarded"]
            for key in ("all", "one", "one_stale", "one_recover", "recovery"):
                self.assertEqual(before[key]["cases"], after[key]["cases"])
                self.assertEqual(
                    before[key]["gain_writes_with_any_on"], 14 * before[key]["cases"]
                )
                self.assertEqual(after[key]["gain_writes_with_any_on"], 0)
            for key in ("all", "one", "one_stale", "drop_reads"):
                self.assertEqual(after[key]["gain_writes"], 0)
            self.assertEqual(after["drop_reads"]["loaded_axes_at_end_each"], 0)
            self.assertEqual(after["stale"]["loaded_axes_at_end_each"], 15)
            self.assertEqual(after["stale"]["gain_writes_with_any_on"], 28)
            self.assertEqual(after["recovery"]["gain_writes"], 28)
            self.assertEqual(after["edge"]["restarts_after_visible_alarm"], 0)
            self.assertEqual(after["edge"]["missed_direct_off"], 0)
            faults = after["faults"]
            self.assertEqual(faults["cases"], 2 * len(faults["names"]))
            self.assertGreater(faults["first_100_post_event_peak_us"], 10_000)
            self.assertEqual(faults["overrun_cases"], 2)
            self.assertEqual(faults["smallest_delay_slots_before_gain"], 31)
            cycle = after["cycle_per_route"]
            old = before["cycle_per_route"]
            self.assertEqual(cycle["first_off"], old["first_off"])
            self.assertEqual(cycle["released"] - old["released"], 30)
            self.assertEqual(cycle["reads"], 30)
            self.assertEqual(cycle["released"] - cycle["first_off"], 44)
