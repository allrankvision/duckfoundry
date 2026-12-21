"""No hardware, application imports, ONNX library or private archives required."""

import hashlib
import math
import struct
import tempfile
import threading
import unittest
from pathlib import Path
from types import SimpleNamespace as NS

import m2_shadow_load as load
import m2_shadow_review as review
import m2_stream_review as stream


class ShadowTests(unittest.TestCase):
    def test_whole_command_and_terminal_default(self):
        calls = []
        bridge = load.DisarmOnly(NS(notify=lambda *a: calls.append(a)))
        current = [1.0] * 15
        default = [2.0] * 15
        c = bridge.owner = NS(
            mode="shadow",
            lock=threading.RLock(),
            arm_pending=False,
            stop_event=threading.Event(),
            seq=5,
            policy=NS(default_deg=default),
            feedback=NS(enabled=False, sample_us=123, targets=current),
        )
        good = load.COMMAND.pack(b"DQC1", 5, 123, 0, 0, 0, 0, *current)
        stop = load.COMMAND.pack(b"DQC1", 6, 0, 0, 0, 0, 0, *default)
        with self.assertRaises(ValueError):
            bridge.notify("duck_command", good)
        with c.lock:
            bridge.notify("duck_command", good)
            for i in range(len(good)):
                with self.subTest(byte=i), self.assertRaises(ValueError):
                    bad = bytearray(good)
                    bad[i] ^= 1
                    bridge.notify("duck_command", bytes(bad))
            with self.assertRaises(ValueError):
                bridge.notify("duck_servo", good)
            c.feedback.enabled = True
            with self.assertRaises(ValueError):
                bridge.notify("duck_command", good)
            c.feedback.enabled = False
            c.seq = 6
            with self.assertRaises(ValueError):
                bridge.notify("duck_command", stop)
            c.mode = "off"
            c.stop_event.set()
            bridge.notify("duck_command", stop)
        self.assertTrue(bridge.denied)
        self.assertEqual(calls, [("duck_command", good), ("duck_command", stop)])

    def test_timing_pair(self):
        events = [
            NS(
                outcome=review.host.PUBLISHED,
                source=3000,
                sample_us=12,
                rx_ns=200,
                point=201,
                requested=200,
            ),
            NS(
                outcome=review.host.PUBLISHED,
                source=3001,
                sample_us=22,
                rx_ns=300,
                point=301,
                requested=300,
            ),
            NS(
                outcome=review.host.SENT,
                source=3001,
                command=3,
                sample_us=22,
                begin=310,
                end=330,
            ),
        ]
        files = {
            "tape0.bin": struct.pack(
                "<16I2Q", 3000, 12, 12, 0, 0, 0, 0, 225, 32767, *([0] * 7), 200, 201
            ),
            "tape1.bin": struct.pack("<5I2Q", 3, 3001, 22, 0, 1, 311, 329),
            "tape2.bin": struct.pack("<I2Q", 0, 100, 101)
            + struct.pack("<I2Q", 2, 102, 106),
        }
        self.assertEqual(review.tapes(files, events, 1), events[-1:])
        for name, offset in (
            ("tape0.bin", 0),
            ("tape0.bin", 64),
            ("tape1.bin", 12),
            ("tape1.bin", 16),
            ("tape2.bin", 20),
        ):
            bad = bytearray(files[name])
            bad[offset] ^= 4
            with self.subTest(name=name, offset=offset), self.assertRaises(ValueError):
                review.tapes({**files, name: bytes(bad)}, events, 1)

    def test_input_source_and_recurrence(self):
        samples = load.SENSORS.pack(*([0] * 6), *([0] * 15)) + load.SENSORS.pack(
            *([0] * 6), *([1] * 15)
        )
        home = (0, -5, -22, -2, 20, 20, 20, 0, 0, 0, 5, 22, 2, -20)
        obs = (
            [0] * 6
            + [math.radians(1 - x) for x in home]
            + [0] * 14
            + [0.1] * 14
            + [0] * 13
        )
        event = {"obs": obs, "source_seq": 3001}
        review.check_input(event, samples, [0.1] * 14)
        with self.assertRaises(ValueError):
            review.check_input(event, samples, [0] * 14)
        with self.assertRaises(ValueError):
            review.check_input({**event, "source_seq": 3000}, samples, [0.1] * 14)

    def test_mixed_models_or_receipts(self):
        with self.assertRaises(ValueError):
            load.checked(b"another model", load.PIN)
        with tempfile.TemporaryDirectory() as name:
            p = Path(name)
            data = {"shadow_load": True, "trace_sha256": {}}
            for f in (
                "pace.log",
                "router.log",
                "mcu.csv",
                "board.bin",
                "host.bin",
                *load.FILES,
            ):
                (p / f).write_bytes(b"trial")
                data["trace_sha256"][f] = hashlib.sha256(b"trial").hexdigest()
            stream.capture_files(p, data)
            for f in load.FILES:
                (p / f).write_bytes(b"other")
                with (
                    self.subTest(f=f),
                    self.assertRaisesRegex(ValueError, "different trial"),
                ):
                    stream.capture_files(p, data)
                (p / f).write_bytes(b"trial")
            data["sensor_replay"] = True
            with self.assertRaisesRegex(ValueError, "manifest"):
                stream.capture_files(p, data)

    def test_no_routes_or_module_startup(self):
        names = (
            "_boot_key",
            "_reply_origin_fresh",
            "_settings_parse",
            "receive_boot_settings",
            "receive_boot_error",
            "receive_reply_origin",
            "receive_boot_survey",
            "receive_pair",
        )
        source = "raise RuntimeError()\n" + "\n".join(
            f"def {k}(): return 1" for k in (*names, "route")
        )
        scope = {}
        exec(load.helpers(source), scope)  # noqa: S102 - local fixture
        self.assertNotIn("route", scope)
        self.assertEqual(scope["receive_pair"](), 1)
        with self.assertRaises(ValueError):
            load.helpers("def route(): return 1")
