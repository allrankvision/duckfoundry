"""Synthetic, offline comparisons without live data or equipment."""

import json
import struct
from copy import deepcopy
from unittest import TestCase

from m2_boot_settings import REGS
from m2_boot_survey import FIELDS, IDS
from m2_live_health import review
from m2_reply_review import SLOTS
from m2_settings_comparison import compare_settings, survey_digest
from test_m2_boot_error import packet
from test_m2_boot_settings import fragments
from test_m2_live_health import window
from test_m2_reply_provenance import frame


def mock_capture(boot, *, split=True):
    n = 1000 + boot * 500

    def status(seq):
        raw = bytearray(228)
        struct.pack_into("<6I2H", raw, 0, seq, seq, 0, 0, 0, 0, 32767, 0)
        raw[88:103] = bytes([28] * 15)
        raw[103:118] = bytes([79] * 15)
        struct.pack_into("<H", raw, 182, 4)
        probe = dict.fromkeys(
            (
                "session",
                "id",
                "phase",
                "on",
                "off",
                "fault",
                "reason",
                "samples",
                "elapsed_us",
            ),
            0,
        )
        return {"off_snapshot": True, "packet": raw.hex(), "ankle_diagnostic": probe}

    def setup(seq):
        result = window(seq)
        for row in result["setup"]["events"]:
            row["imu_us"] = row["sample_us"]
        result["raw"].update(
            boot_pd={str(axis): {"p": 5 + i, "d": 10} for i, axis in enumerate(IDS)},
            bench_imu_us=result["setup"]["events"][-1]["imu_us"],
            voltage_v=7.9,
            voltage_age_ms=100,
            servo_voltage_v={str(axis): 7.9 for axis in IDS},
            cal_done=[False] * 15,
            mcu_invalid_commands=0,
            arm_failed=False,
            mcu_runtime={
                "bridge_ready_us": 500 + boot,
                "servo_writes": 0,
                "seat_failure": 0,
                "reconnects": 0,
            },
        )
        result["setup"]["session"] = f"synthetic-{boot}"
        return result

    parts = fragments()
    digest = 2166136261
    for i, p in enumerate(parts):
        p[4:8] = (n + 105 + i * 20).to_bytes(4, "little")
        p[12:15] = (1900000 + boot).to_bytes(3, "little")
        p[22 + 10 * REGS.index(50)] = 5 + i
        p[22 + 10 * REGS.index(51)] = 10
        for addr, v in ((28, 52), (29, 1), (44, 52), (45, 1)):
            p[22 + 10 * REGS.index(addr)] = (
                0 if split and i in (4, 9) and addr > 40 else v
            )
        for v in p[16:]:
            digest = (digest ^ v) * 16777619 & 0xFFFFFFFF
    for p in parts:
        p[8:12] = digest.to_bytes(4, "little")
    cfg = {
        "packets": [p.hex() for p in parts],
        "complete_transport": True,
        "hardware_clearance": False,
        "boot_only": True,
        "simultaneous": False,
    }
    origin = {
        "simultaneous": False,
        "hardware_clearance": False,
        "historical_only": True,
    }
    for i, (name, offset) in enumerate(zip(SLOTS, (18, 30, 88), strict=True)):
        origin[name] = frame(i + 1, 0, 0, n + offset, 0).hex()
    row = bytes((255, 63, 0, 3, 46, 10, 31, 80, 100, 40, 52, 13, 4, 79, 25 + boot, 0))
    item = {
        "first": status(n + 354),
        "last": status(n + 454),
        "start": setup(n + 410),
        "end": setup(n + 465),
        "elapsed_s": 0.55,
        "boot": {"boot_only": True, "packet": (b"DQB1" + row * 15).hex()},
        "reply_capture": {
            "boot_error": {"boot_only": True, "packet": packet(seq=n + 74).hex()},
            "reply_origin": origin,
        },
        "settings_capture": cfg,
    }
    item["result"] = review(item)
    return item


def witness(a, b):
    return {
        "before_sha256": survey_digest(a),
        "after_sha256": survey_digest(b),
        "before_firmware_sha256": "b" * 64,
        "after_firmware_sha256": "b" * 64,
        "servo_power_interrupted": True,
    }


class Comparison(TestCase):
    def setUp(self):
        self.a = mock_capture(1)
        self.b = mock_capture(2, split=False)

    def run_comparison(self):
        return compare_settings(self.a, self.b, witness=witness(self.a, self.b))

    def blocked(self, reason):
        result = self.run_comparison()
        self.assertIn(reason, result["blockers"])
        self.assertIsNone(result["witnessed_comparison"])
        self.assertFalse(result["hardware_clearance"])

    def test_uniform(self):
        result = self.run_comparison()
        self.assertEqual(result["blockers"], [])
        self.assertEqual(
            result["witnessed_comparison"], "uniform_matches_protection_bytes"
        )
        self.assertFalse(result["atomic_words"] or result["hardware_clearance"])
        self.assertIsNone(result["root_cause"])
        self.assertIsNone(result["effective_current"])
        self.assertNotIn("synthetic-", json.dumps(result))

    def test_repeated_values_new_boot(self):
        self.b = mock_capture(2)
        self.assertEqual(self.run_comparison()["witnessed_comparison"], "same_split")

    def modify_boot(self, field, value):
        p = bytearray.fromhex(self.b["boot"]["packet"])
        p[4 + 2 + FIELDS.index(field)] = value
        self.b["boot"]["packet"] = p.hex()

    def test_boot_voltage_can_disagree_with_later_readings(self):
        for voltage in (74, 87, 120):
            self.modify_boot("decivolts", voltage)
            self.assertEqual(review(self.b)["blockers"], [])
            self.blocked("after_boot_voltage_uncertain")
        self.modify_boot("decivolts", 75)
        # Voltage snapshots are not simultaneous.
        self.assertEqual(self.run_comparison()["blockers"], [])
        self.modify_boot("max_decivolts", 78)
        self.blocked("after_paired_voltage_uncertain")
        self.blocked("after_status_voltage_uncertain")

    def test_median_cannot_hide_a_bad_channel_or_incomplete_packet(self):
        for value in (7.4, 8.7, 12.0, None, False, "7.9"):
            self.a["start"]["raw"]["servo_voltage_v"]["24"] = value
            self.blocked("before_status_voltage_uncertain")
        self.a = mock_capture(1)
        axis = self.b["end"]["raw"]["servo_voltage_v"]
        axis.pop("10")
        self.blocked("after_status_voltage_uncertain")
        axis["99"] = 7.9
        self.blocked("after_status_voltage_uncertain")

    def test_cache_age_and_median_consistency(self):
        for key, value in (
            ("voltage_v", 7.8),
            ("voltage_v", 12.0),
            ("voltage_age_ms", 3000.001),
            ("voltage_age_ms", True),
            ("voltage_age_ms", -1),
            ("servo_voltage_v", None),
        ):
            with self.subTest(key=key, value=value):
                self.b = mock_capture(2)
                self.b["end"]["raw"][key] = value
                self.blocked("after_status_voltage_uncertain")
        raw = self.b["end"]["raw"]
        raw["voltage_age_ms"] = 3000
        raw["servo_voltage_v"] = {str(axis): 8.6 for axis in IDS}
        raw["voltage_v"] = 8.6
        self.assertEqual(self.run_comparison()["blockers"], [])

    def test_imu_ages_include_latest_receipt_and_prior_rows(self):
        end = self.b["end"]
        rows = end["setup"]["events"]
        for bad in (rows[0]["sample_us"] - 75_000, 0, True, -1, 2**32):
            rows[0]["imu_us"] = bad
            self.blocked("after_setup_imu_uncertain")
        rows[0]["imu_us"] = rows[0]["sample_us"]
        rows[1]["imu_us"] = rows[0]["imu_us"] - 1
        self.blocked("after_setup_imu_uncertain")
        rows[1]["imu_us"] = rows[0]["imu_us"]
        self.assertEqual(self.run_comparison()["blockers"], [])
        end["raw"]["feedback_age_ms"] = 10
        for lag in (64_999, 65_000):
            for row in rows:
                row["imu_us"] = row["sample_us"] - lag
            end["raw"]["bench_imu_us"] = rows[-1]["imu_us"]
            if lag == 64_999:
                self.assertEqual(self.run_comparison()["blockers"], [])
            else:
                self.blocked("after_setup_imu_uncertain")

    def test_false_and_float_are_not_zero_status_bytes(self):
        for code in (False, 0.0):
            self.b["end"]["setup"]["events"][0]["servo_errors"][0] = code
            self.blocked("after_setup_servo_status_invalid")
        self.b = mock_capture(2)
        self.b["last"]["ankle_diagnostic"]["on"] = False
        self.blocked("after_individual_probe_history")

    def test_complete_settings_cannot_replace_a_missing_group_read(self):
        for side in ("start", "end"):
            for value in (None, {}, [], {"10": {"p": 5, "d": 10}}):
                with self.subTest(side=side, value=value):
                    self.b = mock_capture(2)
                    self.b[side]["raw"]["boot_pd"] = value
                    self.assertEqual(
                        review(self.b)["settings_review"]["valid_windows"], 300
                    )
                    self.blocked("after_boot_pd_incomplete")
        self.b = mock_capture(2)
        del self.a["end"]["raw"]["boot_pd"]
        self.blocked("before_boot_pd_incomplete")

    def test_gain_cache_requires_the_exact_logical_axes(self):
        pd = self.b["start"]["raw"]["boot_pd"]
        pd["99"] = pd.pop("24")
        self.blocked("after_boot_pd_incomplete")
        pd["24"] = pd.pop("99")
        pd["14"], pd["24"] = pd["24"], pd["14"]
        self.blocked("after_boot_pd_mismatch")
        pd["14"], pd["24"] = pd["24"], pd["14"]
        self.assertEqual(self.run_comparison()["blockers"], [])

    def test_gain_bytes_are_integers_without_extra_or_missing_fields(self):
        for gains in (
            None,
            {"p": 5},
            {"p": 5, "d": 10, "extra": 0},
            {"p": 5.0, "d": 10},
            {"p": 5, "d": True},
            {"p": -1, "d": 10},
            {"p": 5, "d": 256},
        ):
            with self.subTest(gains=gains):
                self.b["end"]["raw"]["boot_pd"]["10"] = gains
                self.blocked("after_boot_pd_invalid")

    def test_stable_wrong_cache_and_one_changed_endpoint_are_both_rejected(self):
        self.a["start"]["raw"]["boot_pd"]["33"]["p"] += 1
        self.blocked("before_boot_pd_mismatch")
        for side in ("start", "end"):
            self.b[side]["raw"]["boot_pd"]["24"]["d"] += 1
        self.blocked("after_boot_pd_mismatch")
        self.assertIn("before_boot_pd_mismatch", self.run_comparison()["blockers"])

    def test_gain_check_never_waives_power_evidence_or_other_faults(self):
        self.b["end"]["raw"]["mcu_runtime"]["servo_writes"] = 1
        self.b["start"]["raw"]["boot_pd"].pop("24")
        result = compare_settings(self.a, self.b)
        self.assertIn("after_boot_pd_incomplete", result["blockers"])
        self.assertIn("after_write_history_uncertain", result["blockers"])
        self.assertIn("servo_power_interruption_unconfirmed", result["blockers"])
        self.assertIsNone(result["witnessed_comparison"])
        self.assertFalse(result["hardware_clearance"])

    def test_descriptive_without_witness(self):
        result = compare_settings(self.a, self.b)
        self.assertIsNone(result["witnessed_comparison"])
        self.assertEqual(
            result["observed_target_byte_pairs"]["after"],
            [{"low": 52, "high": 1, "axes": 15}],
        )
        w = witness(self.a, self.b)
        w["servo_power_interrupted"] = 1
        self.assertIn(
            "servo_power_interruption_unconfirmed",
            compare_settings(self.a, self.b, witness=w)["blockers"],
        )

    def test_bound_evidence_and_firmware(self):
        w = witness(self.b, self.a)
        w["after_firmware_sha256"] = "c" * 64
        issues = compare_settings(self.a, self.b, witness=w)["blockers"]
        self.assertIn("before_witness_unbound", issues)
        self.assertIn("controller_firmware_changed", issues)

    def test_same_session_or_reset_unknown(self):
        for field in ("start", "end"):
            self.b[field]["setup"]["session"] = self.a[field]["setup"]["session"]
        self.blocked("same_session")
        self.b = mock_capture(2)
        for field in ("start", "end"):
            self.b[field]["raw"]["mcu_runtime"]["bridge_ready_us"] = 501
        self.blocked("controller_restart_unverified")

    def test_cache_retransmission_and_identical_report(self):
        self.b = mock_capture(2)
        a = self.a["settings_capture"]["packets"]
        b = self.b["settings_capture"]["packets"]
        # Advance only the report counters. This creates no new physical evidence.
        self.b["settings_capture"]["packets"] = [
            y[:16] + x[16:] for x, y in zip(a, b, strict=True)
        ]
        self.blocked("same_or_indistinguishable_boot_cache")
        self.b = deepcopy(self.a)
        self.blocked("repeated_settings_report")

    def test_missing_or_stale_diagnostics(self):
        for missing in ("settings_capture", "reply_capture", "boot", "end"):
            self.b = mock_capture(2)
            del self.b[missing]
            self.assertIsNone(self.run_comparison()["witnessed_comparison"])
        self.b = mock_capture(2)
        self.b["reply_capture"]["reply_origin"][SLOTS[0]] = None
        self.blocked("after_survey_blocked")

    def test_forged_healthy_summary(self):
        self.b["last"]["packet"] = "00"
        self.blocked("after_invalid_archive")
        self.b = mock_capture(2)
        self.b["result"]["blockers"] = ["forced_failure"]
        self.blocked("after_archive_inconsistent")

    def test_fragment_phase_and_impossible_duplicate(self):
        for delta in (1, 20):
            self.b = mock_capture(2)
            parts = self.b["settings_capture"]["packets"]
            p = bytearray.fromhex(parts[0])
            p[4:8] = (2105 + delta).to_bytes(4, "little")
            parts[0] = p.hex()
            self.b["result"] = review(self.b)
            self.blocked(
                "after_diagnostic_refresh_inconsistent"
                if delta == 1
                else "after_survey_blocked"
            )

    def test_writes_or_probe(self):
        self.b["start"]["raw"]["mcu_runtime"]["servo_writes"] = 1
        self.blocked("after_write_history_uncertain")
        self.b = mock_capture(2)
        for key in ("first", "last"):
            self.b[key]["ankle_diagnostic"].update(
                session=1, id=14, on=1, off=1, phase=5, samples=10, elapsed_us=120000
            )
        self.blocked("after_individual_probe_history")

    def test_firmware_and_boot_status(self):
        p = bytearray.fromhex(self.b["boot"]["packet"])
        p[8] += 1
        self.b["boot"]["packet"] = p.hex()
        self.blocked("fixed_settings_or_servo_firmware_changed")
        p[21] = 2
        self.b["boot"]["packet"] = p.hex()
        self.blocked("after_survey_blocked")

    def test_coherent_circular_refresh(self):
        parts = self.b["settings_capture"]["packets"]
        p = bytearray.fromhex(parts[-1])
        p[4:8] = (1885).to_bytes(4, "little")
        parts[-1] = p.hex()
        self.b["result"] = review(self.b)
        self.assertEqual(self.run_comparison()["blockers"], [])
        # Omitting an interior slot creates a full-period gap despite the 8 s TTL.
        p = bytearray.fromhex(parts[-3])
        p[4:8] = (1845).to_bytes(4, "little")
        parts[-3] = p.hex()
        self.b["result"] = review(self.b)
        self.blocked("after_diagnostic_refresh_inconsistent")

    def test_hidden_diagnostic_failures(self):
        for key in ("boot_error", "reply_origin"):
            self.b = mock_capture(2)
            cache = self.b["reply_capture"][key]
            field = "packet" if key == "boot_error" else SLOTS[0]
            buf = bytearray.fromhex(cache[field])
            if key == "boot_error":
                buf[14] = 1  # A short reply was seen in addition to the full reply.
            else:
                buf[12] = 2  # Contradictory latched window despite a zero event count.
            cache[field] = buf.hex()
            self.b["result"] = review(self.b)
            self.blocked("after_survey_blocked")

    def test_expected_session_boundaries(self):
        self.b["start"]["raw"]["mcu_runtime"]["bridge_ready_us"] += 1
        self.blocked("after_boot_changed")
        self.b = mock_capture(2)
        self.b["end"]["raw"]["cal_done"][1] = True
        self.blocked("after_write_history_uncertain")
