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
