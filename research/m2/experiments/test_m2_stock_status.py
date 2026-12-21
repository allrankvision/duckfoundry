"""Offline snapshots only, no USB or HTTP."""

import unittest

from m2_stock_status import IDS, inspect_status


def status():
    return {
        "mode": "shadow",
        "enabled": False,
        "arming": False,
        "fault_hold": False,
        "mcu_watchdog": False,
        "mcu_calibrating": False,
        "mcu_servo_debug": False,
        "last_error": "",
        "command": [0.0, 0.0, 0.0],
        "mcu_runtime": {"servo_writes": 0},
        "feedback_age_ms": 0.712,
        "voltage_age_ms": 443.7,
        "raw_mask": 32767,
        "imu_ok": True,
        "servo_alarms": {},
        "full_robot_ready": True,
        "control_ready": True,
        "motors": list(IDS),
        "servo_ids": list(IDS),
        "missing_joint_ids": [],
        "servo_voltage_v": {str(m): 7.9 for m in IDS},
        "battery": {"phase": "normal", "low": False},
    }


class StockStatusTest(unittest.TestCase):
    def test_good_snapshot_does_not_grant_clearance(self):
        s = status()
        s["servo_voltage_v"].update({"10": 7.5, "34": 8.6})
        result = inspect_status(s)
        self.assertEqual(result["blockers"], [])
        self.assertFalse(result["hardware_clearance"])
        self.assertEqual(result["voltage_range_v"], [7.5, 8.6])

    def test_live_link_with_no_peripherals(self):
        s = status()
        s.update(
            servo_ids=[],
            missing_joint_ids=list(IDS),
            raw_mask=0,
            imu_ok=False,
            full_robot_ready=False,
            control_ready=False,
            servo_voltage_v={},
        )
        s["mcu_runtime"].update(servo_bus_voltage_mv=0, imu_seq=0)
        result = inspect_status(s)
        self.assertEqual(result["encoder_count"], 0)
        self.assertIsNone(result["voltage_range_v"])
        self.assertEqual(result["outside_ids"], [])
        self.assertEqual(
            set(result["blockers"]),
            {
                "encoder_coverage",
                "imu_unavailable",
                "controller_not_ready",
                "voltage_coverage",
            },
        )

    def test_missing_low_and_wrong_ids(self):
        s = status()
        s["servo_voltage_v"].pop("14")
        s["servo_voltage_v"]["22"] = 7.2
        s["servo_voltage_v"]["42"] = 8.1
        result = inspect_status(s)
        self.assertEqual(result["voltage_channels"], 14)
        self.assertEqual(result["outside_ids"], [22])
        self.assertEqual(
            result["blockers"], ["voltage_coverage", "voltage_out_of_range"]
        )

    def test_old_packet(self):
        s = status()
        s.update(voltage_age_ms=3000.0, feedback_age_ms=75)
        self.assertEqual(inspect_status(s)["blockers"], ["feedback_age"])
        s.update(voltage_age_ms=3000.001, feedback_age_ms=74.9)
        result = inspect_status(s)
        self.assertEqual(result["blockers"], ["voltage_age"])
        self.assertIsNone(result["voltage_range_v"])

    def test_invalid_numbers(self):
        for x in [False, None, 0, -1, "7.9", float("inf"), float("nan")]:
            s = status()
            s["servo_voltage_v"]["14"] = x
            self.assertIn("voltage_coverage", inspect_status(s)["blockers"])

    def test_missing_and_activity(self):
        for key in status().keys() - {"battery"}:
            s = status()
            del s[key]
            self.assertTrue(inspect_status(s)["blockers"], key)
        for patch in [
            {"enabled": True},
            {"arming": True},
            {"command": [True, 0, 0]},
            {"command": [False, 0, 0]},
            {"servo_alarms": {"14": 2}},
            {"mcu_runtime": {"servo_writes": 1}},
            {"mcu_watchdog": True},
            {"raw_mask": 32766},
            {"servo_ids": list(IDS)[::-1]},
        ]:
            self.assertTrue(inspect_status({**status(), **patch})["blockers"], patch)
