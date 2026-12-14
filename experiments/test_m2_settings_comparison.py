"""Synthetic, offline comparisons without live data or equipment."""

import json
import struct
from copy import deepcopy
from unittest import TestCase

from m2_boot_settings import REGS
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
        result["raw"].update(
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
