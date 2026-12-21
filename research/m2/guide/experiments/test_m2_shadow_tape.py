"""Synthetic timing records. Never touch a device."""

import gc
import json
import tempfile
import threading
import time
import unittest
from pathlib import Path
from types import SimpleNamespace

import m2_shadow_review as review
from m2_shadow_tape import FINISH, START, ShadowTape


def frame(i):
    stamp = (10000 * (i - 10)) % review.U32
    return SimpleNamespace(
        seq=START + i,
        sample_us=stamp,
        imu_us=(stamp - 2000) % review.U32,
        command_seq=((i - 1) // 2) % review.U32,
        command_age_us=10000 * ((i - 1) % 2),
        period_us=10000,
        work_us=4400,
        flags=225,
        mask=32767,
        overruns=0,
        report_drops=0,
        invalid_commands=0,
        bad_checksum_mask=0,
        unexpected_length_mask=0,
        invalid_position_mask=0,
        servo_errors=bytes(15),
        enabled=False,
    )


def controller():
    return SimpleNamespace(
        lock=threading.RLock(),
        mode="shadow",
        feedback=SimpleNamespace(seq=FINISH, enabled=False),
        arm_pending=False,
        rx_time=time.monotonic(),
    )


def synthetic():
    tape = ShadowTape((24, 12, 2))
    old = None
    for i in range(23):
        fb = frame(i)
        ns = 1000000000 + i * 10000000
        row = {"seq": fb.seq, "sample_us": fb.sample_us, "rx_ns": ns, "ns": ns + 1000}
        tape.feedback(old, row, True)
        if i % 2 == 0 and i < 22:
            tape.sent(fb, i // 2, 0, 0, ns + 2000, ns + 3000)
        old = fb
    tape.stop(controller())
    return tape


def store(path, tape):
    (path / "info.json").write_text(json.dumps(tape.info()))
    for i in range(3):
        (path / f"tape{i}.bin").write_bytes(tape.view(i))


class TestShadowTape(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name)
        self.tape = synthetic()
        store(self.path, self.tape)
        self.rx, self.tx, self.gc = review.unpack(self.path)

    def run_analysis(self):
        return review.analyze(self.rx, self.tx, self.gc, START + 3, START + 17)

    def test_wrap_and_delay(self):
        report = self.run_analysis()
        self.assertEqual(report["blockers"], [])
        self.assertFalse(report["hardware_clearance"])
        self.assertEqual(report["received"], 15)
        self.assertEqual(report["timing_us"]["mcu_current_source"]["p100"], 20000)
        self.assertEqual(
            report["timing_us"]["mcu_previous_source_adjacent"]["p100"], 30000
        )
        self.assertEqual(self.rx[-1].seq, START + 21)
        self.assertEqual(self.tape.page(0, 0), bytes(self.tape.view(0)))

    def test_closed_control_vs_half_open_notification(self):
        del self.rx[17]
        del self.rx[9]
        report = self.run_analysis()
        self.assertEqual(report["missing"], 2)
        self.assertEqual(report["missing_in_report_interval"], 1)
        self.assertIn("missing_state", report["blockers"])

    def test_never_infer_echo_from_missing_source(self):
        del self.rx[4]
        with self.assertRaisesRegex(ValueError, "unmatched input"):
            self.run_analysis()

    def test_reject_reset_and_missing_guards(self):
        self.rx[8] = self.rx[7]
        with self.assertRaisesRegex(ValueError, "reversed"):
            self.run_analysis()
        self.rx = self.rx[3:]
        with self.assertRaisesRegex(ValueError, "edge"):
            self.run_analysis()

    def test_deadline_and_non_idle(self):
        self.rx[6] = self.rx[6]._replace(flags=227, age=75000)
        self.tx[5] = self.tx[5]._replace(mode=1)
        for i in range(6, len(self.tx)):
            self.tx[i] = self.tx[i]._replace(missed=1)
        for i in range(8, len(self.rx)):
            self.rx[i] = self.rx[i]._replace(invalid=1)
        self.assertEqual(
            set(self.run_analysis()["blockers"]),
            {
                "observed_expiry",
                "unexpected_command",
                "non_idle_or_invalid_state",
                "missed_dispatch_slots",
                "changed_feedback_counters",
            },
        )

    def test_collection_overlap_is_not_a_board_pause(self):
        for rows, fields, index in (
            (self.rx, ("rx_ns", "ns"), 9),
            (self.tx, ("begin", "end"), 5),
        ):
            for i in range(index, len(rows)):
                rows[i] = rows[i]._replace(
                    **{k: getattr(rows[i], k) + 65000000 for k in fields}
                )
        self.gc.append(review.Collection(2, 1090000000, 1100000000))
        report = self.run_analysis()
        self.assertIn("host_pause", report["blockers"])
        self.assertEqual(report["host_pauses"][0]["collections"], [(2, 10000)])
        self.assertEqual(report["host_pauses"][0]["mcu_span_us"], 10000)

    def test_frozen_hash_size_and_invalid_page(self):
        for idx, offset in ((True, 0), (3, 0), (1, 250), (0, -1), (2, 0)):
            with self.assertRaises(ValueError):
                self.tape.page(idx, offset)
        path = self.path / "tape0.bin"
        blob = path.read_bytes()
        for bad in (blob[:-1], bytes(len(blob))):
            path.write_bytes(bad)
            with self.assertRaises(ValueError):
                review.unpack(self.path)

    def test_bounded_storage_and_out_of_order_callbacks(self):
        tape = ShadowTape((0, 0, 0))
        row = {"seq": START, "sample_us": frame(0).sample_us, "rx_ns": 1, "ns": 2}
        tape.feedback(None, row, True)
        tape.feedback(frame(1), row, True)
        tape.feedback(frame(0), row, True)
        tape.sent(frame(0), 0, 0, 0, 1, 2)
        tape.collection_event("start", {})
        tape.collection_event("stop", {"generation": 2})
        self.assertEqual(tape.error, 15)
        tape.stop(controller())
        store(self.path, tape)
        with self.assertRaisesRegex(ValueError, "incomplete"):
            review.unpack(self.path)

    def test_stop_is_guarded_and_detaches_callback(self):
        tape = ShadowTape((2, 2, 2))
        c = controller()
        c._observe_passive_seat = lambda row: row
        c._send_motion_locked = lambda fb, mode, target: target
        c.loop_missed = 0
        c.seq = 1
        tape.attach(c)
        self.addCleanup(
            lambda: (
                gc.callbacks.remove(tape.collection_event)
                if tape.collection_event in gc.callbacks
                else None
            )
        )
        with self.assertRaises(ValueError):
            tape.attach(c)
        self.assertEqual(c._send_motion_locked(frame(0), 0, 42), 42)
        with self.assertRaises(ValueError):
            tape.info()
        for attr, value in (
            ("mode", "policy"),
            ("arm_pending", True),
            ("rx_time", 0),
            ("feedback", SimpleNamespace(seq=FINISH, enabled=True)),
            ("feedback", SimpleNamespace(seq=FINISH - 1, enabled=False)),
        ):
            other = controller()
            setattr(other, attr, value)
            with self.assertRaises(ValueError):
                tape.stop(other)
        c.rx_time = time.monotonic()
        tape.stop(c)
        self.assertNotIn(tape.collection_event, gc.callbacks)
        self.assertFalse(tape.info()["hardware_clearance"])
