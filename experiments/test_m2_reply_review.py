"""Only synthetic data. The observations can add blockers but cannot remove any."""

import unittest

from m2_boot_error import ROW
from m2_reply_review import SLOTS, review_replies
from test_m2_boot_error import packet
from test_m2_reply_provenance import frame, full, short_only


def blank():
    b = {"boot_only": True, "packet": packet().hex()}
    s = {"historical_only": True, "hardware_clearance": False, "simultaneous": False}
    for i, key in enumerate(SLOTS):
        s[key] = frame(i + 1, 0, 0, 50 + i, 0).hex()
    return b, s


class ReplyReview(unittest.TestCase):
    def test_no_clearance_on_clean_slots_or_wrapped_time(self):
        b, s = blank()
        for seq in (40, 2**32 - 4):
            b["packet"] = packet(seq=seq).hex()
            d = review_replies(b, s, 60)
            self.assertEqual(d["blockers"], [])
            self.assertFalse(d["hardware_clearance"])
            self.assertFalse(d["simultaneous"])

    def test_anomaly_retained_amid_absent_sibling(self):
        b, s = blank()
        s[SLOTS[0]] = None
        alarm = full()
        alarm[4] = 2
        s[SLOTS[1]] = alarm.hex()
        s[SLOTS[2]] = short_only().hex()
        b["packet"] = None
        d = review_replies(b, s, 60)
        self.assertTrue(
            {
                "boot_error_pending",
                "first_anomaly_pending",
                "anomaly_windows",
                "full_bit1_windows",
                "nonfull_bit1_windows",
                "reply_counter_discontinuity",
            }
            <= set(d["blockers"])
        )

    def test_wrong_slot_out_of_date_and_future_rejected(self):
        b, s = blank()
        s[SLOTS[0]] = s[SLOTS[2]]
        s[SLOTS[1]] = frame(2, 0, 0, 1000, 0).hex()
        s[SLOTS[2]] = "xx"
        self.assertEqual(
            review_replies(b, s, 900)["blockers"],
            [
                "boot_error_stale",
                "first_anomaly_invalid",
                "first_full_bit1_stale",
                "first_nonfull_bit1_invalid",
            ],
        )

    def test_boot_anomaly_when_every_state_frame_is_clean(self):
        b, s = blank()
        for first in (
            ROW.pack(1, 1, 0, 0, 0, 0, 0, 0, 0, 0),
            ROW.pack(16383, 16383, 0, 0, 0, 0, 0, 0, 0, 2),
            ROW.pack(16383, 16383, 1, 0, 2, 0, 1, 2, 0, 0),
        ):
            b["packet"] = packet(first=first).hex()
            d = review_replies(b, s, 60)
            self.assertEqual(d["blockers"], ["boot_reply_review"])
            self.assertIn("10", d["boot_findings"])

    def test_live_survey_keeps_independent_alarm_and_failed_diagnostics(self):
        from m2_live_health import review
        from test_m2_live_health import evidence, survey

        e = evidence()
        e["last"] = survey(200, alarm=True)
        b, s = blank()
        e["reply_capture"] = {"boot_error": b, "reply_origin": s}
        self.assertEqual(review(e)["blockers"], ["latched_alarm"])
        s[SLOTS[2]] = short_only().hex()
        b["packet"] = None
        d = review(e)
        for failure in (
            "latched_alarm",
            "boot_error_pending",
            "nonfull_bit1_windows",
            "anomaly_windows",
        ):
            self.assertIn(failure, d["blockers"])
        self.assertFalse(d["reply_review"]["hardware_clearance"])

    def test_opt_in_survey_persists_nonfull_bit_with_missing_boot_endpoint(self):
        import json
        from io import BytesIO
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from unittest.mock import patch

        from m2_live_health import collect
        from test_m2_live_health import evidence

        e = evidence()
        _, s = blank()
        s[SLOTS[2]] = short_only().hex()
        with (
            TemporaryDirectory() as tmp,
            patch("m2_live_health.build_opener") as client,
            patch("m2_live_health.time.sleep"),
        ):
            path = Path(tmp) / "case.json"
            client.return_value.open.side_effect = [
                BytesIO(json.dumps(x).encode()) if isinstance(x, dict) else x
                for x in (
                    e["first"],
                    e["start"],
                    e["boot"],
                    OSError(),
                    s,
                    e["last"],
                    e["end"],
                )
            ]
            result = collect("http://localhost", path, reply_evidence=True)
            saved = json.loads(path.read_bytes())
            self.assertEqual(saved["reply_capture"]["boot_error_error"], "OSError")
            self.assertEqual(saved["reply_capture"]["reply_origin"], s)
            self.assertIn("nonfull_bit1_windows", result["blockers"])
            self.assertIn("boot_error_pending", result["blockers"])
            self.assertFalse(result["reply_review"]["hardware_clearance"])
