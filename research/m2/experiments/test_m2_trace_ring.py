"""In-memory C3 trace storage and interval accounting, no hardware."""

import gc
import struct
import unittest
from collections import deque
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace as Row
from unittest.mock import patch

import m2_ring_load as trial
import m2_ring_review as review
from m2_trace_ring import Ring, pack, unpack


def feedback():
    xyz = [-0.0, struct.unpack("<d", bytes.fromhex("200000000000f87f"))[0], 2.125]
    return {
        "kind": "feedback",
        "ns": 2**62,
        "epoch": 1,
        "seq": 42,
        "sample_us": 50,
        "imu_us": 49,
        "command_seq": 5,
        "targets": tuple(xyz * 5),
        "angles": tuple(xyz * 5),
        "mask": 0,
        "enabled": False,
        "imu_ok": True,
        "knee_load_raw": (None, None),
        "rx_ns": 44,
        "imu_acc_ms2": tuple(xyz),
        "imu_gyro_dps": tuple(xyz),
        "fused_gravity": xyz,
        "gyro_corrected": xyz,
        "posture_status": 3,
        "watchdog": True,
        "servo_errors": [0] * 14 + [255],
    }


def tick(i=1):
    return {"kind": "tick", "cycle": i, "ns": 10 * i, "mode": "shadow", "epoch": 0}


class Storage(unittest.TestCase):
    def test_roundtrip(self):
        for x in (
            feedback(),
            tick(),
            {
                "kind": "inference",
                "cycle": 1,
                "ns": 20,
                "source_seq": 10,
                "model": "xgoduck_walk.onnx",
                "obs": [-0.1] * 61,
                "raw_action": [0.1] * 14,
                "filtered_action": [0.2] * 14,
                "policy_targets": [0.3] * 15,
            },
            {
                "kind": "submit",
                "cycle": 1,
                "ns": 22,
                "epoch": 2,
                "command_seq": 3,
                "command_mode": 1,
                "source_seq": 10,
                "target": [-0.7] * 15,
            },
        ):
            self.assertIs(type(pack(x)), bytes)
            self.assertTrue(trial.same(x, unpack(pack(x))))
        self.assertFalse(trial.same(0.0, -0.0))

    def test_future_or_mismatched_fields_are_retained(self):
        for change in (
            {"enabled": 0},
            {"seq": True},
            {"ns": -1},
            {"seq": 1 << 64},
            {"knee_load_raw": (1, None)},
            {"servo_errors": [256] * 15},
            {"angles": [0.0] * 15},
            {"targets": (0.0,)},
            {"imu_acc_ms2": (1, 2, 3)},
            {"extra": 0},
            {"kind": []},
        ):
            row = feedback() | change
            self.assertIs(unpack(pack(row)), row)
        for row in (
            dict(reversed(tick().items())),
            tick() | {"mode": "other"},
            {},
            {"kind": "future"},
        ):
            self.assertIs(pack(row), row)

    def test_install(self):
        for q in (deque(), deque(maxlen=1), deque([tick()], maxlen=6000)):
            with self.assertRaises(ValueError):
                Ring(q)
        with self.assertRaises(TypeError):
            pack(b"invalid")

    def test_bounded_order(self):
        ref = deque(maxlen=6000)
        test = Ring(ref)
        with self.assertRaises(IndexError):
            test[-1]
        for i in range(12010):
            row = tick(i)
            if i % 87 == 0:
                row["extra"] = i
            ref.append(row)
            test.append(row)
            self.assertIs(test[-1], row)
        self.assertEqual(len(test), 6000)
        self.assertEqual(test[0], ref[0])
        self.assertEqual(test[-2], ref[-2])
        self.assertTrue(trial.same(list(test), list(ref)))
        self.assertTrue(trial.same(list(reversed(test)), list(reversed(ref))))

    def test_gc_cleanup_on_error(self):
        original = gc.get_threshold(), gc.callbacks[:], gc.isenabled()

        def fail(*a, mailbox, **kw):
            gc.callbacks.append(mailbox.gc_event)
            raise RuntimeError("aborted")

        with (
            TemporaryDirectory() as tmp,
            patch.object(trial.stream, "exercise", fail),
            self.assertRaisesRegex(RuntimeError, "aborted"),
        ):
            trial.worker(Path(tmp), Path(tmp), "packed")
        self.assertEqual(original, (gc.get_threshold(), gc.callbacks, gc.isenabled()))

    def test_replay_boundary(self):
        rows = trial.source(trial.BASE + 2)
        first, wrapped = rows[0], rows[trial.BASE]
        self.assertEqual(wrapped["seq"], first["seq"] + trial.BASE)
        self.assertEqual(
            wrapped["sample_us"] - rows[trial.BASE - 1]["sample_us"], 10000
        )
        self.assertEqual(
            wrapped["sample_us"] - wrapped["imu_us"],
            first["sample_us"] - first["imu_us"],
        )


class Accounting(unittest.TestCase):
    def test_collection_ranges(self):
        meta = {
            "storage": "packed",
            "threshold": trial.THRESHOLD,
            "retained": 6000,
            "packed": 6000,
            "kinds": {
                "feedback": 2400,
                "tick": 1200,
                "inference": 1200,
                "submit": 1200,
            },
            "gc": [[0, 3, 1, 0, 6, 0], [1, 8, 2, 10, 12, 0]],
        }
        periods = review.intervals(meta, "packed")
        self.assertEqual(review.overlap(4, 9, periods), 3)
        self.assertEqual(review.overlap(6, 8, periods), 0)
        meta["gc"][1][1] = 5
        with self.assertRaisesRegex(ValueError, "bad collection"):
            review.intervals(meta, "packed")

    def test_signed_spacing_and_pending_tail(self):
        sent = [
            Row(source=1, begin=11000),
            Row(source=3, begin=18000, command=2, attempt=15000, acquired=16000),
        ]
        data = {
            "takes": [[1, 1000, 0], [2, 5000, 0], [3, 9000, 0]],
            "rx": [[3, 0, 0, 0, 10000, 0, 0, 12000]],
            "arrivals": [[2, 5, 19000]],
        }
        rx = [
            Row(source=3, rx_ns=12500, attempt=13000, acquired=13500, release_lo=14500)
        ]
        out = review.longest_gap(sent, data, rx)
        self.assertIsNone(out["until_next_tick_us"])
        self.assertEqual(sum(out["parts_us"].values()), 7)
        self.assertEqual(out["parts_us"]["previous_offset"], -10)
        data["takes"].append([4, 18500, 1])
        self.assertEqual(review.longest_gap(sent, data, rx)["until_next_tick_us"], -0.5)


class QueueTests(unittest.TestCase):
    def test_probe_keeps_fifo_and_excludes_control(self):
        import queue

        from m2_queue_probe import observe

        q = queue.Queue(3)
        rows = []
        observe(q, rows)
        a, b = (None, "duck_state", None, [1]), (None, "duck_state", None, [2])
        for v in (a, b, None):
            q.put_nowait(v)
        for v in (a, b, None):
            self.assertIs(q.get_nowait(), v)
        self.assertEqual([r[0] for r in rows], [1, 2])
        self.assertTrue(all(0 < put <= notify <= pop for _, put, notify, pop in rows))

    def test_queue_wait_bounds(self):
        from m2_queue_probe import split

        data = {
            "rx": [[1, 0, 0, 0, 1, 0, 0, 10, 0, 30], [2, 0, 0, 0, 15, 0, 0, 41, 0, 50]],
            "queue_stamps": [[1, 3, 5, 9], [1, 17, 20, 40]],
        }
        first, last = split(data)
        self.assertEqual(first["after_notify"], 4)
        self.assertEqual(last["until_previous_return"], 10)
        self.assertEqual(last["after_notify"], 10)
        self.assertEqual(
            sum(
                last[k]
                for k in (
                    "to_put",
                    "notify",
                    "until_previous_return",
                    "after_notify",
                    "enter",
                )
            ),
            last["total"],
        )
        data["queue_stamps"][1][-1] = 29
        with self.assertRaisesRegex(ValueError, "dispatch order"):
            split(data)
