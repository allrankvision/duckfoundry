"""All bench traces below are synthetic. No I/O beyond the public summary."""

import json
from pathlib import Path
from unittest import TestCase

from m2_unit_contrast import FACTORS, FIXED, contrast, historical_coverage


def block(events=(), factor="harness"):
    plan = {k: "matched" for k in (*FACTORS, *FIXED) if k != factor}
    plan.update(
        factor=factor,
        duration_us=20000,
        max_interval_us=11000,
        bus_id=11,
        unit_tags=["unit-red", "unit-blue"],
        levels=["A", "B"],
    )
    rows = []
    for i in range(4):
        record = {k: v for k, v in plan.items() if k in (*FIXED, *FACTORS, "bus_id")}
        record.update(
            unit_tag=plan["unit_tags"][i // 2],
            physical_tag_verified=True,
            recording_sha256=f"{i + 1:064x}",
        )
        record[factor] = plan["levels"][i % 2]
        samples = []
        for j in range(2 if i in events else 3):
            code = 2 if i in events and j else 0
            samples.append(
                {
                    "seq": (2**32 - 1 + j) % 2**32,
                    "sample_us": (2**32 - 5000 + 10000 * j) % 2**32,
                    "reply_status": code,
                    "decoded_status": code,
                    "unique_checked_reply": True,
                    "independent_supply_ok": True,
                }
            )
        record["samples"] = samples
        rows.append(record)
    return plan, rows


class UnitContrast(TestCase):
    def test_all_sixteen_patterns(self):
        for mask in range(16):
            events = [i for i in range(4) if mask >> i & 1]
            plan, rows = block(events)
            result = contrast(plan, rows[::-1])
            self.assertEqual(
                result["pattern"],
                {
                    0: "not_reproduced",
                    3: "unit_index_0_only",
                    12: "unit_index_1_only",
                    5: "harness_index_0_only",
                    10: "harness_index_1_only",
                }.get(mask, "inconclusive"),
            )
            self.assertEqual(len(result["cells"]), 4)
            self.assertIsNone(result["root_cause"])
            self.assertFalse(
                result["source_authenticated"]
                or result["hardware_clearance"]
                or result["real_acceptance"]
            )
            self.assertEqual(
                [x["elapsed_us"] for x in result["cells"]],
                [10000 if i in events else 20000 for i in range(4)],
            )

    def test_only_one_factor_can_change(self):
        for factor in FACTORS:
            plan, rows = block([0, 2], factor)
            self.assertEqual(contrast(plan, rows)["pattern"], f"{factor}_index_0_only")
            for key in [k for k in (*FIXED, *FACTORS, "bus_id") if k != factor]:
                plan, rows = block([0, 2], factor)
                rows[3][key] = 13 if key == "bus_id" else "changed"
                result = contrast(plan, rows)
                self.assertIn("conditions_changed", result["blockers"])
                self.assertEqual(result["pattern"], "inconclusive")

    def test_ambiguous_exposure_is_not_clean(self):
        for key, value, reason in [
            ("sample_us", 94000, "observation_gap"),
            ("seq", False, "invalid_observation"),
            ("seq", 4, "observation_gap"),
            ("independent_supply_ok", False, "supply_uncertain"),
            ("unique_checked_reply", None, "reply_uncertain"),
            ("decoded_status", 2, "reply_uncertain"),
            ("reply_status", None, "invalid_observation"),
        ]:
            plan, rows = block([0, 1])
            rows[2]["samples"][1][key] = value
            r = contrast(plan, rows)
            self.assertEqual(r["pattern"], "inconclusive")
            self.assertIn(reason, r["blockers"])
        plan, rows = block([0, 1])
        rows[2]["samples"].pop()
        self.assertIn("short_control", contrast(plan, rows)["blockers"])
        rows[0]["samples"][-1].update(reply_status=3, decoded_status=3)
        self.assertIn("unmatched_alarm", contrast(plan, rows)["blockers"])

    def test_missing_tags_and_duplicate_controls(self):
        plan, rows = block([0, 1])
        self.assertIn("incomplete_block", contrast(plan, rows[:3])["blockers"])
        rows[1]["physical_tag_verified"] = 1
        self.assertIn("physical_identity_missing", contrast(plan, rows)["blockers"])
        rows[1]["recording_sha256"] = rows[2]["recording_sha256"]
        with self.assertRaises(ValueError):
            contrast(plan, rows)
        for tags in (["11", "24"], ["unit-x", "unit-x"]):
            plan, rows = block()
            plan["unit_tags"] = tags
            with self.assertRaises(ValueError):
                contrast(plan, rows)

    def test_historical_bus_positions_are_not_physical_tags(self):
        source = (
            Path(__file__).resolve().parents[1]
            / "datasets/hardware/bit1-review-v1.json"
        )
        summary = json.loads(source.read_bytes())
        result = historical_coverage(summary)
        self.assertEqual(
            (
                result["address_onsets"],
                result["addresses_with_onsets"],
                result["same_phase_control_available"],
            ),
            (5, 5, 2),
        )
        self.assertEqual(result["physical_comparisons_supported"], 0)
        self.assertIsNone(result["follows_physical_unit"])
        summary["cross_group_controls_per_onset"].pop()
        with self.assertRaises(ValueError):
            historical_coverage(summary)

    def test_bind_local_recordings_to_one_plan(self):
        from hashlib import sha256
        from tempfile import TemporaryDirectory

        from m2_unit_contrast import read_block

        plan, rows = block([0, 1])
        with TemporaryDirectory() as path:
            root = Path(path)
            p = root / "plan.json"
            p.write_text(json.dumps(plan))
            ids = []
            for row in rows:
                del row["recording_sha256"]
                row["plan_sha256"] = sha256(p.read_bytes()).hexdigest()
                raw = json.dumps(row).encode()
                ids.append(sha256(raw).hexdigest())
                (root / (ids[-1] + ".json")).write_bytes(raw)
            index = root / "recordings.json"
            index.write_text(json.dumps(ids))
            self.assertEqual(read_block(root)["pattern"], "unit_index_0_only")
            p.write_text(json.dumps(plan) + " ")
            with self.assertRaisesRegex(ValueError, "binding"):
                read_block(root)
            p.write_text(json.dumps(plan))
            (root / (ids[0] + ".json")).write_text("{}")
            with self.assertRaisesRegex(ValueError, "digest"):
                read_block(root)
            index.write_text('["../x"]')
            with self.assertRaisesRegex(ValueError, "name"):
                read_block(root)
            p.write_text('{"bus_id":11,"bus_id":11}')
            with self.assertRaisesRegex(ValueError, "Duplicate"):
                read_block(root)
