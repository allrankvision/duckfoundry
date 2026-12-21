"""Pinned local receiver. Never bind to the application's private directory."""

import socket
import tempfile
import threading
import unittest
from pathlib import Path
from types import SimpleNamespace as NS
from unittest.mock import patch

import m2_stop_candidate as candidate
import m2_stop_lifecycle as life
from m2_shadow_load import BASE


class MouthTest(unittest.TestCase):
    def setUp(self):
        path = BASE / "mouth_ipc.py"
        if not path.exists():
            self.skipTest("requires pinned release archive")
        self.source = path.read_bytes()
        code = candidate.mouth(self.source)
        env = {}
        exec(compile(code, "<pinned receiver>", "exec"), env)  # noqa: S102 - pinned local receiver
        self.path = (
            Path(self.enterContext(tempfile.TemporaryDirectory(dir="/tmp"))) / "mouth"
        )
        self.sent = threading.Event()
        self.rx = env["MouthReceiver"](self.path, "test", lambda: self.sent.set())
        self.sender = env["MouthSender"](self.path, "test")
        self.addCleanup(self.sender.close)
        self.addCleanup(self.rx.close)

    def test_round_trip(self):
        self.rx.start()
        self.sender.send({})
        self.assertTrue(self.sent.wait(1))
        self.rx.close()
        self.assertEqual(self.rx.accepted, 1)
        self.assertFalse(self.path.exists())
        self.assertFalse(self.rx.thread.is_alive())

    def test_preserve_other_names(self):
        peer = self.enterContext(socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM))
        peer.bind(str(self.path))
        original = self.path.stat()
        with self.assertRaises(OSError):
            self.rx.start()
        self.rx.close()
        self.assertEqual(self.path.stat().st_ino, original.st_ino)
        self.sender.send({})
        peer.settimeout(0.5)
        self.assertIn(b"test", peer.recv(128))

    def test_replaced_path(self):
        self.rx.start()
        self.path.unlink()
        self.path.write_text("foreign")
        with self.assertRaisesRegex(RuntimeError, "replaced"):
            self.rx.close()
        self.assertEqual(self.path.read_text(), "foreign")

    def test_half_started_owner(self):
        calls = []
        stop = threading.Event()
        worker = threading.Thread(target=stop.wait)
        timer = threading.Thread(target=stop.wait)
        empty = NS(start=lambda: None, close=lambda: None, stop=threading.Event())
        start = threading.Thread.start

        def fail(thread):
            if thread.name == "tts-mouth-receiver":
                raise OSError("mouth")
            start(thread)

        with (
            patch.object(threading.Thread, "start", fail),
            self.assertRaisesRegex(OSError, "mouth"),
        ):
            life.run(
                NS(
                    stop_event=stop,
                    stop=lambda: calls.append("terminal"),
                    servo_feedback_log=NS(close=lambda: calls.append("log")),
                ),
                NS(start=timer.start, thread=timer),
                worker,
                NS(disconnect=lambda: calls.append("disconnect")),
                empty,
                empty,
                empty,
                empty,
                self.rx,
                empty,
                empty,
                None,
            )
        self.assertEqual(calls, ["terminal", "disconnect", "log"])
        self.assertIsNone(self.rx.thread.ident)
        self.assertEqual(self.rx.socket.fileno(), -1)
        self.assertFalse(self.path.exists())
