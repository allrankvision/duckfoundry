"""Synthetic DQO2 validation. No devices or private captures required."""

import unittest
from types import SimpleNamespace
from unittest.mock import patch

from m2_reply_provenance import HEADER, HOST, IDS, MASKS, SIZE, decode, transform


def frame(slot=1, issues=1, bit1=1, seq=10, window=4, nonfull=0):
    buf = bytearray(SIZE)
    HEADER.pack_into(
        buf, 0, b"DQO2", slot, b"\0" * 3, seq, window, issues, bit1, nonfull
    )
    return buf


def full(header=2, status=2):
    pkt = frame()
    MASKS.pack_into(pkt, HEADER.size, 32767, 0, 0, 0, 0, int(header != status), 0, 0, 0)
    for column, value in enumerate((header, status, header, status, header & status)):
        pkt[HEADER.size + MASKS.size + column * len(IDS)] = value
    return pkt


def short_only():
    pkt = frame(3, 2, 0, nonfull=1)
    tip = 1 << (len(IDS) - 1)
    MASKS.pack_into(pkt, HEADER.size, 32767 ^ tip, tip, 0, 0, 0, 0, 0, 0, 0)
    pkt[HEADER.size + MASKS.size + 6 * len(IDS) - 1] = 2
    return pkt


class Evidence(unittest.TestCase):
    def test_nonfull_is_independent_to_last_axis(self):
        decoded = decode(short_only())
        self.assertEqual(decoded["slot"], "first_nonfull_bit1")
        self.assertEqual(decoded["nonfull_bit1_windows"], 1)
        self.assertEqual(decoded["full_bit1_windows"], 0)
        row = decoded["axes"][IDS[-1]]
        self.assertIsNone(row["header_or"])
        self.assertEqual(row["short_header_or"], 2)
        self.assertIsNone(row["first_abnormal_pair"])
        self.assertIsNone(decode(frame(3, 1, 0, window=0))["axes"])
        with self.assertRaises(ValueError):
            decode(frame(3, 2, 0, nonfull=1))

    def test_counter_equality_saturation_and_overlapping_windows(self):
        for bad in (
            frame(1, 1, 1),
            frame(1, 1, 0, nonfull=1),
            frame(1, 1, 0, nonfull=2),
            frame(2, 1, 1, nonfull=1),
        ):
            with self.assertRaises(ValueError):
                decode(bad)
        saturated = frame(1, 0xFFFFFFFF, 0xFFFFFFFF, nonfull=0xFFFFFFFF)
        self.assertEqual(decode(saturated)["anomaly_windows"], 0xFFFFFFFF)
        pkt = full()
        pkt[24] = 1
        pkt[HEADER.size + 2] = pkt[HEADER.size + 6] = 1
        pkt[HEADER.size + MASKS.size + 5 * len(IDS)] = 2
        for slot in (1, 2, 3):
            pkt[4] = slot
            item = decode(pkt)
            self.assertEqual(item["anomaly_windows"], 1)
            self.assertEqual(item["full_bit1_windows"], 1)
            self.assertEqual(item["nonfull_bit1_windows"], 1)

    def test_future_sequence_and_u32_rollover(self):
        for seq, window in ((10, 11), (0, 1 << 31), (0xFFFFFFFF, 0)):
            with self.assertRaises(ValueError):
                decode(frame(1, 1, 0, seq, window))
        self.assertEqual(
            decode(frame(1, 1, 0, 2, 0xFFFFFFFE))["window_seq"], 0xFFFFFFFE
        )
        with self.assertRaises(ValueError):
            decode(frame(1, 2, 0, 9, 9))

    def test_empty_slot_is_not_zero_reply(self):
        pkt = frame(2, 1, 0, window=0)
        res = decode(pkt)
        self.assertIsNone(res["axes"])
        self.assertIsNone(res["window_seq"])
        self.assertFalse(res["hardware_clearance"])
        pkt[HEADER.size] = 1
        with self.assertRaises(ValueError):
            decode(pkt)

    def test_full_and_missing_are_distinct(self):
        pkt = full(0, 2)
        pkt[HEADER.size] &= ~2
        res = decode(pkt)
        self.assertIsNone(res["root_cause"])
        first, missing, ok = (res["axes"][m] for m in IDS[:3])
        self.assertEqual(first["first_abnormal_pair"], [0, 2])
        self.assertEqual(first["status_or"], 2)
        self.assertEqual(first["common_bits_same_packet"], 0)
        self.assertTrue(first["fields_differed"])
        self.assertIsNone(missing["header_or"])
        self.assertIsNone(missing["fields_differed"])
        self.assertEqual(ok["header_or"], 0)
        self.assertFalse(ok["fields_differed"])

    def test_all_nonzero_header_and_status_codes(self):
        for code in range(1, 256):
            pkt = full(code, code)
            if not code & 2:
                pkt[20] = 0
            item = decode(pkt)["axes"][IDS[0]]
            self.assertEqual(item["common_bits_same_packet"], code)
            self.assertEqual(item["first_abnormal_pair"], [code, code])

    def test_malformed_envelope_and_contradictions(self):
        pkt = full()
        for n in range(SIZE):
            with self.assertRaises(ValueError):
                decode(pkt[:n])
        for index, value in [
            (0, 0),
            (4, 0),
            (5, 1),
            (-1, 1),
            (16, 0),
            (20, 0),
            (24, 2),
            (28, 254),
            (29, 255),
            (30, 1),
            (32, 1),
            (34, 1),
            (36, 1),
            (38, 1),
            (40, 1),
            (46, 3),
            (61, 0),
            (76, 0),
            (91, 0),
            (106, 0),
            (121, 1),
            (136, 1),
        ]:
            with self.subTest(index=index):
                broken = pkt.copy()
                broken[index] = value
                with self.assertRaises(ValueError):
                    decode(broken)
        with self.assertRaises(ValueError):
            decode(pkt + b"0")

    def test_no_full_replies_and_clean_full_duplicate(self):
        pkt = frame(bit1=0)
        row = decode(pkt)["axes"][IDS[0]]
        self.assertFalse(row["full_seen"])
        self.assertIsNone(row["first_abnormal_pair"])
        MASKS.pack_into(pkt, HEADER.size, 32767, 0, 0, 1, 1, 0, 0, 0, 0)
        row = decode(pkt)["axes"][IDS[0]]
        self.assertTrue(row["duplicate_full"])
        self.assertEqual(row["header_or"], 0)
        self.assertIsNone(row["first_abnormal_pair"])

    def test_cache_requires_matching_feedback_and_epoch(self):
        controller = SimpleNamespace(
            trace_session=1,
            trace_epoch=1,
            feedback=SimpleNamespace(seq=10),
            rx_time=0.99,
        )
        scope = {"controller": controller}
        exec(HOST, scope)  # noqa: S102 - trusted constant from the local overlay
        read, receive = scope["reply_origin_status"], scope["receive_reply_origin"]
        first, second, third = full(), full(), short_only()
        second[4] = 2
        with patch("time.monotonic", return_value=1):
            receive(first)
            receive(list(second))
            receive(third)
            self.assertEqual(read()["first_anomaly"], first.hex())
            self.assertEqual(read()["first_full_bit1"], second.hex())
            self.assertEqual(read()["first_nonfull_bit1"], third.hex())
            self.assertFalse(read()["simultaneous"])
            self.assertFalse(read()["hardware_clearance"])
            controller.feedback.seq += 1
            receive(second)
            self.assertIsNone(read()["first_full_bit1"])
            controller.trace_epoch += 1
            self.assertIsNone(read()["first_anomaly"])
            controller.feedback.seq -= 1
            receive(first)
        with patch("time.monotonic", return_value=10):
            controller.rx_time = 10
            self.assertIsNone(read()["first_anomaly"])
            receive(first)
            self.assertIsNotNone(read()["first_anomaly"])
            receive([True] * SIZE)
            self.assertIsNone(read()["first_anomaly"])
            receive(first)
            receive(b"x" * SIZE)
            self.assertIsNone(read()["first_anomaly"])

    def test_bad_feedback_time_and_future_packet_cannot_refresh_cache(self):
        controller = SimpleNamespace(
            trace_session=1, trace_epoch=2, feedback=SimpleNamespace(seq=10), rx_time=2
        )
        scope = {"controller": controller}
        exec(HOST, scope)  # noqa: S102 - trusted constant from the local overlay
        read, receive = scope["reply_origin_status"], scope["receive_reply_origin"]
        with patch("time.monotonic", return_value=2):
            for bad in (
                frame(1, 1, 0, 10, 11),
                frame(1, 1, 1),
                frame(1, 1, 0, nonfull=1),
            ):
                receive(full())
                receive(bad)
                self.assertIsNone(read()["first_anomaly"])
            for rx in (0.0, 1.90, 2.1, float("nan"), None):
                controller.rx_time = 2
                receive(short_only())
                self.assertIsNotNone(read()["first_nonfull_bit1"])
                controller.rx_time = rx
                self.assertIsNone(read()["first_nonfull_bit1"])
                receive(short_only())
                controller.rx_time = 2
                self.assertIsNone(read()["first_nonfull_bit1"])

    def test_staging_rejects_unknown_or_already_staged_sources(self):
        for bus in ("", "DQR1", "DQO2"):
            with self.assertRaises(ValueError):
                transform(bus, "", "")
