"""Offline controls for matched source, lock and DISARM clock evidence."""

import struct
import unittest
from types import SimpleNamespace

import m2_lease_phase as phase
import m2_slot_concurrent as slot
from m2_lease_collision import intersect


class Replay(unittest.TestCase):
    def setUp(self):
        self.source = phase.rows(106)
        self.events = []
        for i in range(50):
            idx = phase.PRIME + 2 * i + 1
            r = self.source[idx]
            due = phase.NS * idx
            packet = struct.pack(
                "<4sIIIBBH15f",
                b"DQC1",
                i + 1,
                r["sample_us"],
                0,
                0,
                0,
                0,
                *([0.0] * 15),
            )
            self.events.append(
                [
                    phase.LAYOUT[i % 5],
                    i + 1,
                    r["seq"],
                    due,
                    due,
                    due + 1,
                    due + 2,
                    due + 3,
                    due + 4,
                    due + 5,
                    packet.hex(),
                ]
            )

    def check_run(self):
        r = {
            "arm": "full",
            "block": 0,
            "start": 0,
            "pins": {},
            "events": self.events,
            "hardware_clearance": False,
        }
        return phase.validate(r, self.source, "full", 0, {})

    def test_controls(self):
        result = self.check_run()
        self.assertEqual(result[0]["service"], 2)
        self.assertIsNone(result[1]["poll"])
        self.assertEqual(result[2]["poll"], 1)
        self.assertEqual(phase.compare([20, 40, 60], [25, 10, 30])["faster"], 2)

    def test_source(self):
        self.events[0][2] += 1
        with self.assertRaisesRegex(ValueError, "phase or source"):
            self.check_run()

    def test_packet(self):
        p = bytearray.fromhex(self.events[0][-1])
        p[16] = 1
        self.events[0][-1] = p.hex()
        with self.assertRaisesRegex(ValueError, "unsafe"):
            self.check_run()

    def test_window(self):
        self.events[-1][8] = 0
        with self.assertRaisesRegex(ValueError, "order"):
            self.check_run()

    def test_locks(self):
        holds = [
            ("voice-motion-lease", 100, 110, 120),
            ("MainThread", 121, 122, 124),
            ("policy50", 115, 130, 150),
        ]
        self.assertEqual(intersect(holds), [0, 0, 5])
        holds[1] = ("MainThread", 112, 112, 121)
        with self.assertRaisesRegex(ValueError, "inconsistent"):
            intersect(holds)

    def test_unknown_gc(self):
        t = SimpleNamespace(source=1, rx_ns=0, end=2_000_000)
        rx = {1: SimpleNamespace(release_lo=1_000_000)}
        r = {"poll": [(2_000_000, 3_000_000)]}
        self.assertIsNone(slot.tail(rx, [t], r)["spikes"][0]["gc_us"])
        r["collections"] = [["start", 2, 1_500_000, 5], ["stop", 2, 2_500_000, 5]]
        spike = slot.tail(rx, [t], r)["spikes"][0]
        self.assertEqual(spike["gc_us"], [[2, 500]])
        self.assertFalse(spike["poll_overlap"])

    def test_bad_gc(self):
        for records in [[["start", 1, 0, 1]], [["start", 2, 0, 2], ["stop", 2, 1, 1]]]:
            with self.assertRaises(ValueError):
                slot.collections_in_window(records)

    def test_wrong_slot(self):
        with self.assertRaisesRegex(ValueError, "digest"):
            slot.timer_class(b"class IdleClock:\n    pass")

    def test_derived_slot(self):
        trees = slot.host_pair()
        self.assertEqual(
            [k for k in trees["full"] if trees["full"][k] != trees["lite"][k]],
            ["motion_access.py"],
        )
        self.assertTrue(
            callable(slot.timer_class(trees["full"][slot.COCKPIT]).dispatch)
        )
