"""Synthetic DQJ1 observations. Never accesses a serial device."""

from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

from m2_boot_error import HOST as BOOT_HOST
from m2_boot_settings import HOST, REGS, SIZE, _settings_complete, decode, transform
from m2_reply_provenance import HOST as ORIGIN_HOST


def fragments():
    buf = bytearray(SIZE)
    buf[:4] = b"DQJ1"
    for i, addr in enumerate(REGS):
        off = 16 + 10 * i
        buf[off : off + 2] = bytes((16, 1))
        buf[off + 6] = 0 if addr == 40 else addr
    value = 2166136261
    for b in buf[16:] * 15:
        value = ((value ^ b) * 16777619) & 0xFFFFFFFF
    buf[8:12] = value.to_bytes(4, "little")
    parts = []
    for i in range(15):
        buf[15] = i
        buf[4:8] = (i + 100).to_bytes(4, "little")
        parts.append(buf.copy())
    return parts


class Settings(TestCase):
    def setUp(self):
        self.ctrl = SimpleNamespace(
            trace_session="a",
            trace_epoch=1,
            rx_time=10,
            feedback=SimpleNamespace(seq=100),
        )
        namespace = {"controller": self.ctrl}
        exec(BOOT_HOST + ORIGIN_HOST + HOST, namespace)  # noqa: S102 - local overlay only
        self.receive = namespace["receive_boot_settings"]
        self.status = namespace["boot_settings_status"]
        clock = patch("time.monotonic", return_value=10.01)
        self.clock = clock.start()
        self.addCleanup(clock.stop)
        self.parts = fragments()

    def fill(self):
        for i, p in enumerate(self.parts):
            self.ctrl.feedback.seq = i + 100
            self.receive(list(p))

    def test_nonatomic(self):
        self.assertTrue(_settings_complete(self.parts))
        x = decode(self.parts[14])
        self.assertFalse(x["atomic_words"] or x["hardware_clearance"])
        self.assertEqual([w["byte"] for w in x["windows"]], [0, *REGS[1:-1], 0])
        self.fill()
        self.assertTrue(self.status()["complete_transport"])
        self.assertFalse(
            self.status()["simultaneous"] or self.status()["hardware_clearance"]
        )

    def test_incomplete_and_corrupt(self):
        self.receive(self.parts[0])
        self.assertFalse(self.status()["complete_transport"])
        self.parts[4][32] ^= 1
        self.fill()
        self.assertFalse(any(self.status()["packets"]))

    def test_bad_torque_both(self):
        p = self.parts[0]
        p[-4] = 1
        self.assertTrue(all(w["byte"] is None for w in decode(p)["windows"]))
        p[22] = 1
        with self.assertRaises(ValueError):
            decode(p)

    def test_bad_format(self):
        for change in (b"", b"abc", bytes(SIZE), self.parts[0][:-1]):
            with self.assertRaises(ValueError):
                decode(change)
        for pos, value in [(15, 15), (16, 17), (25, 1), (16, 0), (16, 19)]:
            p = self.parts[0].copy()
            p[pos] = value
            with self.assertRaises(ValueError):
                decode(p)

    def test_freshness(self):
        self.fill()
        self.clock.return_value = 10.09
        self.assertFalse(any(self.status()["packets"]))
        self.ctrl.rx_time = 10.09
        self.ctrl.trace_epoch += 1
        self.assertFalse(any(self.status()["packets"]))
        self.fill()
        self.ctrl.trace_session = "b"
        self.assertFalse(any(self.status()["packets"]))
        self.fill()
        self.clock.return_value = self.ctrl.rx_time = 18.10
        self.assertFalse(any(self.status()["packets"]))

    def test_session_restart_seq_and_bad_message(self):
        self.receive(self.parts[1])
        self.assertFalse(any(self.status()["packets"]))
        self.ctrl.rx_time = 9.9
        self.receive(self.parts[0])
        self.ctrl.rx_time = 10
        self.assertFalse(any(self.status()["packets"]))
        self.fill()
        self.ctrl.feedback.seq = 0
        self.assertFalse(any(self.status()["packets"]))
        self.ctrl.feedback.seq = 114
        self.receive([True] * SIZE)
        self.assertFalse(any(self.status()["packets"]))

    def test_conflict(self):
        self.fill()
        p = self.parts[-1]
        p[32] ^= 2
        self.receive(p)
        self.assertFalse(any(self.status()["packets"]))

    def test_strict_overlay(self):
        with self.assertRaises(ValueError):
            transform("", "", "")
