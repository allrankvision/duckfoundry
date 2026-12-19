"""Diagnostic protocol regression checks. No USB access."""

import unittest
from types import SimpleNamespace
from unittest.mock import patch

from m2_boot_error import HOST, REGS, ROW, SIZE, decode


def packet(*, seq=40, first=None):
    row = ROW.pack(16383, 16383, 0, 0, 0, 0, 0, 0, 0, 0)
    return b"DQE1" + seq.to_bytes(4, "little") + (first or row) + 14 * row


class BootHeader(unittest.TestCase):
    def setUp(self):
        timer = patch("time.monotonic", return_value=10.0)
        timer.start()
        self.addCleanup(timer.stop)
        self.control = SimpleNamespace(
            trace_session="a",
            trace_epoch=2,
            feedback=SimpleNamespace(seq=40),
            rx_time=10.0,
        )
        space = {"controller": self.control}
        exec(HOST, space)  # noqa: S102 -- fixed module constant used in the staged application
        self.receive = space["receive_boot_error"]
        self.status = space["boot_error_status"]

    def test_unknown_until_matched_and_never_clearance(self):
        self.assertIsNone(self.status()["packet"])
        p = packet()
        self.assertEqual(len(p), SIZE)
        self.receive(list(p))
        row = decode(bytes.fromhex(self.status()["packet"]))
        self.assertFalse(row["hardware_clearance"])
        self.assertEqual(row["axes"][34]["returned"], list(REGS))
        self.assertEqual(row["axes"][34]["error_or"], 0)
        self.assertEqual(row["axes"][34]["status_data_or"], 0)
        self.assertIsNone(row["axes"][34]["short_error_or"])

    def test_invalid_clears_cache(self):
        p = packet()
        for invalid in (
            p[:-1],
            b"DQB1" + p[4:],
            p + b"0",
            [],
            1,
            None,
            [True] * SIZE,
            [500] * SIZE,
            [-1] * SIZE,
            {},
            "abc",
        ):
            self.receive(p)
            self.receive(invalid)
            self.assertIsNone(self.status()["packet"])
            with self.assertRaises(ValueError):
                decode(invalid)

    def test_matching_sequence_still_needs_recent_feedback(self):
        for receipt in (None, True, 0.0, 10.1, 9.924, float("nan")):
            self.control.rx_time = receipt
            self.receive(packet())
            self.assertIsNone(self.status()["packet"])
        self.control.rx_time = 9.926
        self.receive(packet())
        self.assertIsNotNone(self.status()["packet"])

    def test_clock_and_epoch(self):
        with patch("time.monotonic", return_value=10):
            self.receive(packet())
        with patch("time.monotonic", return_value=18.1):
            self.assertIsNone(self.status()["packet"])
        self.receive(packet())
        self.control.trace_epoch += 1
        self.assertIsNone(self.status()["packet"])
        self.receive(packet())
        self.control.trace_session = "b"
        self.assertIsNone(self.status()["packet"])
        self.receive(packet(seq=41))
        self.assertIsNone(self.status()["packet"])
        self.control.feedback = None
        self.receive(packet())
        self.assertIsNone(self.status()["packet"])

    def test_absent_torque_reply_is_not_zero(self):
        p = packet(first=ROW.pack(1, 0, 0, 0, 0, 0, 0, 0, 0, 0))
        self.receive(p)
        value = decode(bytes.fromhex(self.status()["packet"]))["axes"][10]
        self.assertEqual(value["attempted"], [40])
        self.assertEqual(value["returned"], [])
        self.assertIsNone(value["error_or"])

    def test_error_and_short_are_separate(self):
        p = packet(first=ROW.pack(16383, 16383, 8192, 4, 2, 8, 14, 2, 3, 2))
        self.receive(p)
        value = decode(bytes.fromhex(self.status()["packet"]))["axes"][10]
        self.assertEqual(value["first_error_window"], 65)
        self.assertEqual(value["first_error"], 2)
        self.assertEqual(value["status_data_or"], 2)
        self.assertEqual(value["short_windows"], [1])
        self.assertEqual(value["short_error_or"], 8)
        self.assertTrue(value["clean_after_error"])

    def test_contradictions(self):
        zero = (1, 0, 0, 0, 0, 0, 0, 0, 0, 0)
        for i, v in enumerate([0x4000, 2, 1, 2, 2, 2, 1, 2, 8, 2]):
            bad = list(zero)
            bad[i] = v
            p = packet(first=ROW.pack(*bad))
            self.receive(p)
            self.assertIsNone(self.status()["packet"])
            with self.assertRaises(ValueError):
                decode(p)

    def test_injected_host_and_decoder_agree_on_every_one_bit_mutation(self):
        valid = packet(first=ROW.pack(16383, 16383, 10, 4, 10, 2, 2, 8, 3, 2))
        for bit in range(8 * len(valid)):
            mutated = bytearray(valid)
            mutated[bit // 8] ^= 1 << (bit % 8)
            self.receive(mutated)
            try:
                evidence = decode(mutated)
            except ValueError:
                expected = None
            else:
                expected = mutated.hex() if evidence["report_seq"] == 40 else None
            self.assertEqual(self.status()["packet"], expected, bit)
