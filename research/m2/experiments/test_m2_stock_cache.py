"""Exercise fail-fast ordering with synthetic stock replies."""
import struct
import unittest

from m2_stock_cache import review
from test_m2_stock_status import status


def snapshot(seq):
    s = status()
    s.update(mcu_seq=seq, uptime_s=seq / 100, sequence_gaps=0)
    s["battery"]["below_threshold"] = False
    s["mcu_runtime"].update(imu_seq=seq, reconnects=0, imu_errors=0,
                            bridge_failures=0, notify_drops=1)
    return s


def packet(seq, offset=111, value=80):
    data = bytearray(228)
    struct.pack_into("<6I2H", data, 0, seq, seq, 0, 0, 0, 0, 32767, 0)
    struct.pack_into("<H", data, 182, 4)
    data[103:118] = bytes([80] * 15)
    data[offset] = value
    return dict(off_snapshot=True, packet=data.hex())


class CacheTest(unittest.TestCase):
    def setUp(self):
        self.calls = []
        self.items = {
            "a": snapshot(100), "pair1": packet(90),
            "pair2": packet(290, 111, 76), "b": snapshot(310),
        }

    def read(self, name, endpoint):
        self.assertEqual(endpoint, "servo/status-pair" if name.startswith("pair") else "status")
        self.calls.append(name)
        t = len(self.calls) * 10
        return dict(start_ns=t, end_ns=t+1, raw=self.items[name])

    def test_minimum_source(self):
        result = review(self.read)
        self.assertEqual(self.calls, list(self.items))
        self.assertEqual(result["minima"][23], {"volts": 7.6, "sources": ["pair2"]})
        self.assertEqual(result["minima"][10]["sources"], ["a", "b"])
        self.assertEqual(result["minimum_v"], 7.6)
        self.assertEqual(result["first_survey_minus_opening_frames"], -10)
        self.assertEqual(result["snapshot_minimum_v"]["pair2"], 7.6)
        for k in ("continuous_coverage", "boot_verified", "hardware_clearance"):
            self.assertIs(result[k], False)

    def test_first_status_stops(self):
        for change in (dict(servo_voltage_v={}), dict(servo_alarms={"10": 1}),
                       dict(enabled=True), dict(battery={"phase": "low"})):
            self.calls.clear()
            self.items["a"] = snapshot(100) | change
            with self.assertRaises(ValueError):
                review(self.read)
            self.assertEqual(self.calls, ["a"])

    def test_packet_stops(self):
        for offset, value in [(111, 74), (117, 87), (28, 1), (43, 1), (24, 1),
                              (8, 1), (12, 1), (16, 1), (26, 1), (118, 1)]:
            self.calls.clear()
            self.items["pair1"] = packet(90, offset, value)
            with self.assertRaises(ValueError):
                review(self.read)
            self.assertEqual(len(self.calls), 2)

    def test_reused_or_changed_survey(self):
        for pair in (packet(90), packet(99), packet(290, 184, 1),
                     packet(290) | dict(off_snapshot=False)):
            self.calls.clear()
            self.items["pair2"] = pair
            with self.assertRaises(ValueError):
                review(self.read)
            self.assertEqual(len(self.calls), 3)

    def test_end_discontinuity(self):
        for change in (dict(mcu_seq=289), dict(sequence_gaps=1), dict(uptime_s=0),
                       dict(feedback_age_ms=75)):
            self.items["b"] = snapshot(310) | change
            with self.assertRaises(ValueError):
                review(self.read)
        for field in ("imu_seq", "reconnects", "notify_drops"):
            self.items["b"] = snapshot(310)
            self.items["b"]["mcu_runtime"][field] = 0 if field != "reconnects" else 1
            with self.assertRaises(ValueError):
                review(self.read)

    def test_reordered(self):
        with self.assertRaisesRegex(ValueError, "overlapping"):
            review(lambda k, e: self.read(k, e) | dict(start_ns=0))
