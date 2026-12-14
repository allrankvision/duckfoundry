import json
import unittest
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from m2_live_health import collect, review, voltage_series
from test_m2_live_health import evidence, survey


class BootReadiness(unittest.TestCase):
    def test_pending_boot_blocks_without_hiding_independent_faults(self):
        data = evidence()
        data["first"] = survey(100, low=23)
        data["last"] = survey(200, alarm=True)
        for empty in (None, ""):
            with self.subTest(packet=empty):
                data["boot"]["packet"] = empty
                self.assertEqual(
                    review(data)["blockers"],
                    [
                        "boot_not_ready",
                        "latched_alarm",
                        "survey_unavailable",
                        "voltage_23",
                    ],
                )
                with self.assertRaises(ValueError):
                    voltage_series([data])

    def test_pending_capture_is_retained_even_if_closing_window_fails(self):
        data = evidence()
        data["boot"]["packet"] = None
        for fail in (False, True):
            with (
                self.subTest(fail=fail),
                TemporaryDirectory() as tmp,
                patch("m2_live_health.build_opener") as client,
                patch("m2_live_health.time.sleep"),
            ):
                replies = [
                    BytesIO(json.dumps(data[k]).encode())
                    for k in ("first", "start", "boot", "last", "end")
                ]
                if fail:
                    replies[-1] = OSError()
                client.return_value.open.side_effect = replies
                path = Path(tmp) / "survey.json"
                result = collect("http://localhost", path)
                self.assertEqual(client.return_value.open.call_count, 5)
                self.assertEqual(
                    result["blockers"], ["boot_not_ready", "survey_unavailable"]
                )
                self.assertEqual(json.loads(path.read_text())["boot"], data["boot"])

    def test_invalid_packet_is_not_pending(self):
        data = evidence()
        for boot in (
            {"boot_only": False, "packet": None},
            {"boot_only": True, "packet": "00"},
        ):
            with self.assertRaises(ValueError):
                review(dict(data, boot=boot))


class SettingsReadiness(unittest.TestCase):
    def capture(self, *items):
        data = evidence()
        with (
            TemporaryDirectory() as tmp,
            patch("m2_live_health.build_opener") as client,
            patch("m2_live_health.time.sleep"),
        ):
            replies = [
                data["first"],
                data["start"],
                data["boot"],
                *items,
                data["last"],
                data["end"],
            ]
            client.return_value.open.side_effect = [
                BytesIO(json.dumps(d).encode()) if not isinstance(d, Exception) else d
                for d in replies
            ]
            path = Path(tmp) / "survey.json"
            result = collect("http://localhost", path, settings_evidence=True)
            self.assertEqual(client.return_value.open.call_count, len(replies))
            return result, json.loads(path.read_text())

    def setUp(self):
        from test_m2_boot_settings import fragments

        self.view = {
            "boot_only": True,
            "hardware_clearance": False,
            "simultaneous": False,
            "complete_transport": True,
            "packets": [x.hex() for x in fragments()],
        }
        self.empty = {**self.view, "packets": [None] * 15, "complete_transport": False}

    def test_retry_empty_preserves_both_views(self):
        r, data = self.capture(self.empty, self.view)
        self.assertFalse(r["blockers"])
        self.assertEqual(data["settings_initial"], self.empty)
        self.assertEqual(data["settings_capture"], self.view)
        data["settings_initial"] = self.view
        self.assertIn("settings_invalid_retry", review(data)["blockers"])

    def test_second_empty_or_missing_is_not_success(self):
        for missing in (self.empty, OSError()):
            r, data = self.capture(self.empty, missing)
            self.assertIn("settings_pending", r["blockers"])
            self.assertEqual(data["settings_initial"], self.empty)

    def test_partial_or_malformed_not_retried(self):
        partial = {**self.empty, "packets": self.view["packets"][:1] + [None] * 14}
        for item in (partial, {}, None, {**self.empty, "hardware_clearance": 0}):
            r, data = self.capture(item)
            self.assertTrue(r["blockers"])
            self.assertNotIn("settings_initial", data)
