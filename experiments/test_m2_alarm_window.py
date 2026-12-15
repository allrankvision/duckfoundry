"""Synthetic packets. All offsets refer to the archived protocol formats."""

import struct
import unittest

from m2_alarm_window import reconcile
from m2_reply_provenance import HEADER, IDS, MASKS, SIZE


def packet(*pairs, i=0, seq=5, short=False):
    p = bytearray(SIZE)
    HEADER.pack_into(
        p,
        0,
        b"DQO2",
        3 if short else 2,
        bytes(3),
        (seq + 7) % 2**32,
        seq,
        1,
        int(not short),
        int(short),
    )
    bit = 1 << i
    dup = bit if len(pairs) > 1 else 0
    diff = bit if any(h != s for h, s in pairs) else 0
    MASKS.pack_into(
        p,
        HEADER.size,
        32767 ^ (bit if short else 0),
        bit if short else 0,
        0,
        dup,
        dup,
        diff,
        0,
        0,
        0,
    )
    first = next(((h, s) for h, s in pairs if h or s), (0, 0))
    h = s = c = 0
    for a, b in pairs:
        h |= a
        s |= b
        c |= a & b
    for col, n in enumerate((*first, h, s, c, 2 if short else 0, 0)):
        p[HEADER.size + MASKS.size + 15 * col + i] = n
    return p


def alarm(h=2, s=2, *, i=0, seq=6, last=5, valid=True):
    p = bytearray(184)
    hit = int(bool(h or s))
    struct.pack_into(
        "<6I2H", p, 0, seq, 1, 0, hit, 0, last if hit else 0, 32767, hit << i
    )
    p[28 + i] = h
    p[43 + i] = s if valid else 255
    struct.pack_into("<H", p, 118, (1 << i) if valid else 0)
    struct.pack_into("<H", p, 182, 2)
    return p


class WindowTest(unittest.TestCase):
    def test_duplicate_and_paired_all_axes(self):
        for i, motor in enumerate(IDS):
            for pairs, expected in [
                ([(2, 0), (0, 2)], False),
                ([(2, 2)], True),
                ([(0, 0), (2, 2)], True),
                ([(2, 2), (0, 0)], True),
            ]:
                with self.subTest(i=i, pairs=pairs):
                    r = reconcile(
                        packet(*pairs, i=i), alarm(i=i), same_acquisition=True
                    )
                    self.assertEqual(r["alignment"], "same_window")
                    z = r["observations"][motor]
                    self.assertTrue(z["latched_field_overlap_bit1"])
                    self.assertIs(z["origin_common_bit1_in_full_packet"], expected)
                    self.assertEqual(z["origin_duplicate"], len(pairs) > 1)
                    self.assertEqual(
                        z["comparison"],
                        None if expected else "latched_overlap_without_paired_full_bit",
                    )
                    self.assertIsNone(r["root_cause"])
                    self.assertFalse(
                        r["physical_request_verified"]
                        or r["hardware_clearance"]
                        or r["real_acceptance"]
                    )

    def test_lost_status_preserved_without_manufacturing_a_header(self):
        p = packet((0, 2), (0, 0))
        bad = reconcile(p, alarm(0, 0), same_acquisition=True)
        self.assertEqual(bad["alignment"], "no_latched_alarm")
        z = bad["observations"][IDS[0]]
        self.assertIsNone(z["latched_header"])
        self.assertTrue(z["origin_full_bit1"])
        self.assertEqual(z["comparison"], "origin_bit_without_survey_alarm")
        matched = reconcile(p, alarm(0, 2), same_acquisition=True)
        self.assertIsNone(matched["observations"][IDS[0]]["comparison"])

    def test_short_only_and_missing_register(self):
        z = reconcile(
            packet(short=True), alarm(2, 0, valid=False), same_acquisition=True
        )["observations"][IDS[0]]
        self.assertIsNone(z["origin_common_bit1_in_full_packet"])
        self.assertIsNone(z["latched_field_overlap_bit1"])
        self.assertTrue(z["origin_nonfull_bit1"])

    def test_archived_status_formats(self):
        for size, version in [(120, None), (184, 2), (200, 3), (228, 4)]:
            for valid in (False, True):
                with self.subTest(size=size, valid=valid):
                    raw = alarm(valid=valid)[:size]
                    if version is not None:
                        raw.extend(bytes(size - len(raw)))
                        struct.pack_into("<H", raw, 182, version)
                    r = reconcile(packet((2, 2)), raw, same_acquisition=True)
                    z = r["observations"][IDS[0]]
                    self.assertEqual(z["latched_status"], 2 if valid else None)
                    self.assertIs(
                        z["latched_field_overlap_bit1"], True if valid else None
                    )

    def test_ambiguous_or_inconsistent_history(self):
        p = packet((2, 2))
        r = reconcile(p, alarm(0, 0, seq=5 + 2**31), same_acquisition=True)
        self.assertEqual(r["alignment"], "survey_older_or_ambiguous")
        self.assertIsNone(r["observations"][IDS[0]]["comparison"])
        bad_mask = alarm()
        struct.pack_into("<H", bad_mask, 26, 0)
        no_event = alarm(0, 0)
        struct.pack_into("<I", no_event, 20, 3)
        for bad in (bad_mask, no_event, alarm(seq=5 + 2**31)):
            with self.assertRaises(ValueError):
                reconcile(p, bad)

    def test_no_alignment_by_default_or_across_windows(self):
        p = packet((2, 0), (0, 2))
        for snapshot, same, why in [
            (alarm(), False, "unverified_acquisition"),
            (alarm(last=6), True, "different_windows"),
            (alarm(seq=4, last=4), True, "survey_older_or_ambiguous"),
        ]:
            r = reconcile(p, snapshot, same_acquisition=same)
            self.assertEqual(r["alignment"], why)
            self.assertIsNone(r["observations"][IDS[0]]["comparison"])

    def test_zero_window_after_wrap_and_conflicting_axis(self):
        r = reconcile(packet((2, 2), seq=0), alarm(last=0, i=1), same_acquisition=True)
        self.assertEqual(r["alignment"], "same_window")
        self.assertEqual(
            r["observations"][IDS[0]]["comparison"], "origin_bit_missing_from_axis_mask"
        )
        self.assertEqual(len(r["observations"]), 2)
        r = reconcile(
            packet((2, 2), seq=2**32 - 1),
            alarm(seq=0, last=2**32 - 1),
            same_acquisition=True,
        )
        self.assertEqual(r["alignment"], "same_window")

    def test_empty_or_unrelated_origin(self):
        empty = bytearray(SIZE)
        HEADER.pack_into(empty, 0, b"DQO2", 2, bytes(3), 12, 0, 1, 0, 1)
        for p, expected in [
            (empty, "empty_origin"),
            (packet(short=True), "different_windows"),
        ]:
            r = reconcile(p, alarm(seq=8, last=7), same_acquisition=True)
            self.assertEqual(r["alignment"], expected)
            z = r["observations"][IDS[0]]
            self.assertTrue(z["latched_field_overlap_bit1"])
            self.assertIsNone(z["origin_common_bit1_in_full_packet"])
            self.assertIsNone(z["comparison"])

    def test_full_reply_and_different_alarm_in_same_window(self):
        for pairs in [[(2, 2), (4, 0)], [(4, 0), (2, 2)]]:
            z = reconcile(packet(*pairs), alarm(4, 0), same_acquisition=True)[
                "observations"
            ][IDS[0]]
            self.assertTrue(z["origin_common_bit1_in_full_packet"])
            self.assertFalse(z["latched_field_overlap_bit1"])
            self.assertEqual(z["comparison"], "paired_full_bit_not_in_latched_overlap")

    def test_reject_inconsistent_packets(self):
        p = packet((2, 2))
        with self.assertRaises(TypeError):
            reconcile(p, None)
        for bad in [alarm()[:-1], alarm(seq=3, last=5), b""]:
            with self.assertRaises(ValueError):
                reconcile(p, bad)
        with self.assertRaises(ValueError):
            reconcile(p, alarm(), same_acquisition=1)
        with self.assertRaises(ValueError):
            reconcile(p[:-1], alarm())
