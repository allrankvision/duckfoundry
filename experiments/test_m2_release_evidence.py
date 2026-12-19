"""Cross-check summaries without using controller code or flight logs."""

import json
import unittest
from collections import Counter
from pathlib import Path

from m2_dual_tap import compare
from test_m2_dual_tap import example

DATA = Path(__file__).resolve().parents[1] / "datasets" / "hardware"


def report(name):
    row = json.loads((DATA / (name + "-v1.json")).read_bytes())
    if row["hardware_clearance"] is not False or row["real_acceptance"] is not False:
        raise ValueError("Simulation cannot be hardware evidence")
    return row


class ReleaseEvidence(unittest.TestCase):
    def test_round_records(self):
        manifest = report("paired-dynamics")
        ledger = report("paired-rounds")
        stats = manifest["summary"]
        rows = [dict(zip(ledger["columns"], r, strict=True)) for r in ledger["rows"]]
        self.assertEqual(stats["cycles"], len(rows))
        self.assertEqual(stats["series"], sum(manifest["finished"].values()))
        self.assertEqual(
            manifest["nominal_inputs"] + manifest["reused_stress_inputs"],
            stats["series"] + sum(manifest["not_started"].values()),
        )
        self.assertEqual(stats["current_tick_confirmations"], len(rows))
        self.assertEqual(
            [(r["series"], r["round"]) for r in rows],
            [(i + 1, j + 1) for i in range(stats["series"]) for j in range(5)],
        )
        for key, threshold in (
            ("stand_ms", 10000),
            ("first_lower_source_hold_ms", 10000),
            ("powered_seat_ms", 3000),
            ("off_ms", 3000),
        ):
            shortest = min(r[key] for r in rows)
            self.assertGreaterEqual(shortest, threshold)
            self.assertEqual(
                stats["minimum_ms"][key.removeprefix("powered_")], shortest
            )
        pressure = min(r["minimum_required_foot_fraction"] for r in rows)
        self.assertEqual(stats["pressure"]["required"]["minimum_sum"], pressure)
        self.assertGreaterEqual(pressure, 0.9)
        self.assertEqual(
            max(r["peak_descent_mm_s"] for r in rows), stats["peak_descent_mm_s"]
        )

    def test_interrupted_release(self):
        data = report("release-interruptions")
        totals = Counter()
        self.assertEqual(len({(x["case"], x["jitter"]) for x in data["pairs"]}), 26)
        for row in data["pairs"]:
            prior, now = row["prior_tail_ms"], row["current_tail_ms"]
            totals["prior_short"] += prior is not None and prior < 3000
            totals["current_short"] += now is not None and now < 3000
            totals["credited"] += row["host_credit"] is True
            totals["fault"] += row["current"] == "fault"
            if now is None:
                self.assertIsNone(row["host_credit"])
                self.assertEqual(row["current"], "fault")
            else:
                self.assertIs(row["fresh_exit_pulse"], True)
                self.assertIs(row["host_credit"], now >= 3000)
                self.assertEqual(now < 3000, row["case"] == "final_flight")
        self.assertEqual(totals, data["totals"])

    def test_negotiation(self):
        for row in report("release-interruptions")["protocol_preparation"]:
            self.assertIs(row["enabled"], False)
            self.assertEqual(
                row["preparing"], row["marker"] == int(row["revision"] == "revision")
            )

    def test_public_synthetic_comparisons(self):
        stored = report("dual-tap")
        self.assertIsNone(stored["historical_root_cause"])
        self.assertEqual(stored["independent_hardware_taps"], 0)
        for label, near, far in (
            ("matched_alarm", "alarm", "alarm"),
            ("checksum_bit_difference", "alarm", "clean"),
            ("pwm_bit_difference", "alarm", "clean_pwm"),
            ("latch_disagreement", "clean", "clean"),
            ("invalid_tap_checksum", "alarm", "two_bit_invalid"),
        ):
            actual = compare(example(near=near, far=far))
            expected = stored["synthetic_dual_tap_cases"][label]
            self.assertEqual(actual["comparison"], expected["comparison"])
            self.assertEqual(actual["reason"], expected["reason"])
            self.assertEqual(
                actual["different_target_reply_bits"], expected["target_bit_difference"]
            )
            self.assertIsNone(actual["root_cause"])
