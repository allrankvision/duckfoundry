"""Bounded dispatch timing, source fidelity and trace export guards."""

import unittest
from collections import deque
from unittest.mock import patch

import m2_queue_clock as clock
import m2_trace_snapshot as snap
from m2_queue_clock_review import stages, timelines
from m2_trace_ring import Ring, unpack


class Timing(unittest.TestCase):
    def setUp(self):
        self.raw = [12, 4000, 0, 0, 100, 0, 11, 220, 22, 240]
        self.row = [
            12,
            1,
            1,
            110,
            120,
            130,
            140,
            55,
            180,
            190,
            200,
            30,
            35,
            41,
            49,
            51,
            54,
            11,
            22,
        ]

    def test_release_bounds(self):
        r = stages(self.row, self.raw, 50)
        self.assertEqual((r["before_restore_min"], r["before_restore_max"]), (40, 50))
        self.assertEqual(r["restore_cpu"], 2)
        self.assertEqual(r["post_release_off_cpu_min"], 32)

    def test_late_release_stamp_never_creates_negative_wait(self):
        self.row[6] = 280
        self.assertEqual(stages(self.row, self.raw, 50)["before_restore_min"], 0)

    def test_already_awake(self):
        self.row[8] = 115
        r = stages(self.row, self.raw, 50)
        self.assertEqual(r["before_restore_max"], 0)
        self.assertEqual(r["restore"], 75)

    def test_no_waiter_and_first_unobserved_start(self):
        self.row[7] = self.row[13] = 0
        self.assertNotIn("park_to_wake_cpu", stages(self.row, self.raw, 0))
        self.row[2] = self.row[8] = self.row[9] = self.row[14] = self.row[15] = 0
        r = stages(self.row, self.raw, 165)
        self.assertEqual(r["backlog"], 45)
        self.assertNotIn("before_restore_min", r)

    def test_inconsistent_timeline(self):
        for index, value in (
            (0, 13),
            (2, 0),
            (5, 119),
            (7, 40),
            (8, 191),
            (9, 126),
            (11, 41),
            (14, 39),
            (17, 22),
            (18, 11),
        ):
            row = self.row.copy()
            row[index] = value
            with self.assertRaises(ValueError):
                stages(row, self.raw, 50)

    def test_overwritten_early_arrival(self):
        record = {
            "queue_clock": {
                "mode": "plain",
                "fields": clock.FIELDS,
                "rows": [self.row],
            },
            "storage_probe": {"gc": [[0, 120, 11, 0, 210, 1]], "gc_cpu": [[11, 70]]},
            "arrivals": [[1, 4000, 245], [2, 5000, 249]],
            "takes": [[12, 10, 0], [13, 250, 2]],
            "rx": [self.raw],
        }
        (r,) = timelines(record, "plain")
        self.assertEqual(r["next_margin"], 5)
        self.assertFalse(r["picked_next"])
        self.assertEqual(r["gc_overlap"], 90)
        record["storage_probe"]["gc_cpu"][0][0] = 22
        with self.assertRaisesRegex(ValueError, "GC owner"):
            timelines(record, "plain")


class Export(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.files = snap.slot.host_pair()["lite"]
        cls.original = snap.readers(cls.files, False)
        cls.candidate = snap.readers(cls.files, True)

    def setUp(self):
        self.data = {
            "events": [
                {
                    "kind": "feedback",
                    "seq": 1,
                    "angles": (),
                    "enabled": False,
                    "watchdog": False,
                    "imu_ok": True,
                    "mask": 32767,
                    "servo_errors": [0] * 15,
                    "epoch": 1,
                    "sample_us": 12000001,
                }
            ],
            "session": "test",
            "cycle": 1,
            "motor_ids": [],
            "policy_ids": [],
        }

    def test_pin_rejects_altered_reader(self):
        files = self.files.copy()
        files["posture_cockpit.py"] = files["posture_cockpit.py"].replace(
            b"if controller.mode not in", b"if False and controller.mode not in"
        )
        with self.assertRaisesRegex(ValueError, "reader changed"):
            snap.readers(files, True)

    def test_bounds_and_fallback(self):
        ring = Ring(deque(maxlen=6000))
        for i in range(6000):
            ring.append({"kind": "future", "i": i})
        tail = snap.snapshot(ring, 2)
        ring.append({"kind": "future", "i": 6000})
        self.assertEqual([unpack(x)["i"] for x in tail], [5999, 5998])
        self.assertEqual(snap.snapshot(ring, 0), ())
        with self.assertRaises(TypeError):
            snap.snapshot(deque())

    def test_decode_is_outside_lock_and_snapshot_survives_rollover(self):
        self.data["events"] = [
            {"kind": "tick", "cycle": 1, "ns": 10, "mode": "shadow", "epoch": 1}
        ] * 5999 + self.data["events"]
        seen = []

        def check_decode(item):
            self.assertFalse(c.lock.held)
            if not seen:
                c.trace_events.append({"kind": "new"})
                c.trace_cycle += 1
            seen.append(1)
            return unpack(item)

        _, original = snap.bind(self.original, self.data, "deque")
        expected = original["cycle"]()
        with patch.object(snap, "unpack", check_decode):
            c, fns = snap.bind(self.candidate, self.data, "deferred")
            self.assertTrue(snap.same(fns["cycle"](), expected))
        self.assertEqual(len(seen), 6000)

    def test_unsafe_and_partial_windows(self):
        for mode, pending, enabled, arming in (
            ("posture_v1", False, False, False),
            ("shadow", True, False, False),
            ("off", False, True, False),
            ("off", False, None, False),
            ("off", False, False, True),
            ("off", False, False, False),
        ):
            errors = []
            for code, name in ((self.original, "deque"), (self.candidate, "deferred")):
                c, fns = snap.bind(code, self.data, name)
                c.mode, c.arm_pending = mode, pending
                c.status().update(enabled=enabled, arming=arming)
                with self.assertRaises(ValueError) as ctx:
                    fns["idle"]()
                self.assertFalse(c.lock.held)
                errors.append(ctx.exception.args)
            self.assertEqual(errors[0], errors[1])
            self.assertEqual(errors[0][0], 409)
