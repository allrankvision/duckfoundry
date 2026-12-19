"""Entirely synthetic passive records. No UART or hardware interfaces."""

import json
from copy import deepcopy
from unittest import TestCase

from m2_boot_survey import IDS
from m2_reply_provenance import HEADER, MASKS, SIZE
from m2_wire_review import SCHEMA, review


def _packet(*data):
    return bytes((255, 255, *data, 255 - sum(data) % 256))


def _reply(axis, header=0, status=0, high=0):
    return _packet(axis, 12, header, 42, high, 0, 0, 0, 0, 79, 28, 0, status)


def _rows(tx, rx):
    rows = []
    t = 120
    for label, stream in (("tx", tx), ("rx", rx)):
        for v in stream:
            rows.append(
                {
                    "index": len(rows),
                    "start_us": t,
                    "stop_us": t + 10,
                    "value": v,
                    "direction": label,
                }
            )
            t += 10
        t += 20
    return rows


def example(
    *,
    first=None,
    masks=(32767, 0, 0, 0, 0, 0, 0, 0, 0),
    values=(2, 2, 2, 2, 2, 0, 0),
    slot=2,
    full=1,
    nonfull=0,
    broadcast_echo=False,
):
    """A single fully bracketed read. Times are synthetic and already clock-aligned."""
    packet = bytearray(SIZE)
    HEADER.pack_into(packet, 0, b"DQO2", slot, b"\x00" * 3, 107, 100, 1, full, nonfull)
    MASKS.pack_into(packet, HEADER.size, *masks)
    for i, v in enumerate(values):
        packet[HEADER.size + MASKS.size + 15 * i] = v
    tx = _packet(254, 19, 130, 56, 10, *IDS)
    rx = (tx if broadcast_echo else b"") + (
        _reply(IDS[0], 2, 2) if first is None else first
    )
    rx += b"".join(_reply(i) for i in IDS[1:])
    return {
        "schema": SCHEMA,
        "mcu": {
            "capture": "synthetic",
            "epoch": 1,
            "window_seq": 100,
            "report_seq": 107,
            "slot": ("first_anomaly", "first_full_bit1", "first_nonfull_bit1")[
                slot - 1
            ],
            "gate": "measured_state_collection",
            "gate_evidence": "mock boundary capture",
            "open_us": 100,
            "close_us": 4100,
            "packet": packet.hex(),
        },
        "external": {
            "capture": "synthetic",
            "epoch": 1,
            "window_seq": 100,
            "kind": "independent_uart",
            "clock": "unwrapped_mcu_us",
            "sync_evidence": "mock clock bounds",
            "direction_evidence": "mock direction markers",
            "relative_error_bound_us": 2,
            "start_us": 10,
            "stop_us": 4300,
            "complete": True,
            "framing_errors": 0,
            "dropped_bytes": 0,
            "bytes": _rows(tx, rx),
        },
    }


class WireReview(TestCase):
    def test_full_and_redaction(self):
        src = example()
        copy = deepcopy(src)
        result = review(src)
        self.assertEqual(copy, src)
        self.assertEqual(result["comparison"], "agree")
        self.assertEqual(result["differing_axes"], 0)
        self.assertEqual(result["axes"][0]["wire"]["first_abnormal_pair"], [2, 2])
        self.assertEqual(result["axes"][0]["wire"]["common_bits_same_packet"], 2)
        self.assertEqual(result["axes"][0]["single_status65_comparison"], "agree")
        self.assertEqual(len(result["axes"]), 15)
        self.assertNotIn("synthetic", json.dumps(result))
        self.assertNotIn(src["mcu"]["packet"], json.dumps(result))
        self.assertFalse(
            result["hardware_clearance"] or result["external_provenance_verified"]
        )
        self.assertIsNone(result["request_ownership"])
        self.assertIsNone(result["root_cause"])

    def test_good_checksum_disagrees(self):
        r = review(example(first=_reply(IDS[0], 2, 0)))
        self.assertEqual(r["comparison"], "different")
        self.assertEqual(r["differing_axes"], 1)
        self.assertEqual(r["axes"][0]["single_status65_comparison"], "different")
        self.assertEqual(
            set(r["axes"][0]["differing_fields"]),
            {
                "first_abnormal_pair",
                "fields_differed",
                "status_or",
                "common_bits_same_packet",
            },
        )
        self.assertIsNone(r["root_cause"])

    def test_short_instead_of_data(self):
        r = review(
            example(
                first=_packet(IDS[0], 2, 2),
                masks=(32766, 1, 0, 0, 0, 0, 0, 0, 0),
                values=(0, 0, 0, 0, 0, 2, 0),
                slot=3,
                full=0,
                nonfull=1,
            )
        )
        self.assertEqual(r["axes_without_paired_full"], 1)
        self.assertEqual(r["comparison"], "unknown")
        self.assertEqual(r["retained_fields_comparison"], "agree")
        axis = r["axes"][0]
        self.assertEqual(axis["wire"]["short_header_or"], 2)
        self.assertIsNone(axis["wire"]["status_or"])
        self.assertEqual(axis["single_status65_comparison"], "unknown")
        self.assertFalse(axis["differing_fields"])

    def test_only_one_field_in_each_of_two_packets(self):
        body = _reply(IDS[0], 2, 0) + _reply(IDS[0], 0, 2)
        r = review(
            example(
                first=body,
                masks=(32767, 0, 0, 1, 1, 1, 0, 0, 0),
                values=(2, 0, 2, 2, 0, 0, 0),
            )
        )
        self.assertEqual(r["comparison"], "agree")
        axis = r["axes"][0]
        self.assertEqual(axis["single_status65_comparison"], "unknown")
        self.assertEqual(axis["wire"]["common_bits_same_packet"], 0)
        self.assertTrue(axis["wire"]["duplicate_full"])
        self.assertEqual(axis["wire"]["first_abnormal_pair"], [2, 0])

    def test_valid_read_echo_not_full_alarm(self):
        body = bytes([255]) + _packet(IDS[0], 4, 2, 56, 10) + _reply(IDS[0])
        r = review(
            example(
                first=body,
                masks=(32767, 0, 1, 1, 0, 0, 1, 0, 0),
                values=(0, 0, 0, 0, 0, 0, 2),
                slot=3,
                full=0,
                nonfull=1,
                broadcast_echo=True,
            )
        )
        self.assertEqual(r["possible_broadcast_echoes"], 1)
        self.assertEqual(r["comparison"], "agree")
        axis = r["axes"][0]
        self.assertEqual(axis["packets"][0]["kind"], "possible_read_echo")
        self.assertTrue(axis["wire"]["possible_read_echo"])
        self.assertEqual(axis["wire"]["header_or"], 0)

    def test_checksum_fault_is_not_a_header(self):
        damaged = bytearray(_reply(IDS[0], 2, 2))
        damaged[-1] ^= 1
        r = review(
            example(
                first=damaged,
                masks=(32766, 0, 0, 0, 0, 0, 0, 1, 0),
                values=(0,) * 7,
                slot=1,
                full=0,
            )
        )
        axis = r["axes"][0]
        self.assertTrue(axis["wire"]["bad_checksum_seen"])
        self.assertIsNone(axis["wire"]["header_or"])
        self.assertIsNone(axis["packets"][0]["status65"])
        self.assertEqual(axis["single_status65_comparison"], "unknown")

    def test_invalid_position_and_late_unexpected_lengths(self):
        body = _packet(IDS[0], 3, 0, 5) + _reply(IDS[0], 2, 2, 16)
        r = review(example(first=body, masks=(32767, 0, 1, 1, 0, 0, 0, 0, 1)))
        self.assertEqual(r["comparison"], "agree")
        axis = r["axes"][0]
        self.assertTrue(axis["wire"]["invalid_position_seen"])
        self.assertEqual(axis["wire"]["other_length_header_or"], 0)

    def unknown(self, src):
        r = review(src)
        self.assertEqual(r["comparison"], "unknown")
        self.assertTrue(r["reason"])
        self.assertEqual(r["axes"], [])
        self.assertFalse(r["hardware_clearance"])

    def test_unavailable_or_misbound_slot(self):
        for key, value in (
            ("epoch", 2),
            ("window_seq", 101),
            ("report_seq", 100),
            ("slot", "first_anomaly"),
            ("packet", "00"),
            ("gate", "nominal"),
            ("gate_evidence", ""),
            ("capture", "different"),
        ):
            src = example()
            src["mcu"][key] = value
            self.unknown(src)
        src = example()
        p = bytearray(SIZE)
        HEADER.pack_into(p, 0, b"DQO2", 2, bytes(3), 107, 0, 0, 0, 0)
        src["mcu"]["packet"] = p.hex()
        self.assertEqual(review(src)["reason"], "empty_latch")

    def test_clock_gaps_and_independence(self):
        for key, value in (
            ("window_seq", 107),
            ("epoch", True),
            ("capture", "other"),
            ("kind", "mcu"),
            ("start_us", 100),
            ("stop_us", 4100),
            ("complete", False),
            ("relative_error_bound_us", 21),
            ("relative_error_bound_us", -1),
            ("clock", "host"),
            ("dropped_bytes", 1),
            ("framing_errors", 1),
            ("direction_evidence", ""),
            ("sync_evidence", None),
            ("bytes", []),
        ):
            src = example()
            src["external"][key] = value
            self.unknown(src)
        src = example()
        del src["external"]
        self.assertEqual(review(src)["reason"], "missing_external_capture")

    def test_bad_transaction_or_truncation(self):
        for key, value in (
            ("value", 17),
            ("index", 222),
            ("direction", "rx"),
            ("start_us", 5),
            ("value", True),
        ):
            src = example()
            src["external"]["bytes"][6][key] = value
            self.unknown(src)
        src = example()
        src["external"]["bytes"].pop()
        self.unknown(src)
        for body in (bytes((0,)), _reply(1), bytes((255, 255, 10, 29))):
            self.unknown(example(first=body))

    def test_byte_outside_the_window_is_not_counted(self):
        src = example()
        rows = src["external"]["bytes"]
        rows.append(
            {
                "start_us": 4120,
                "stop_us": 4130,
                "index": len(rows),
                "value": 255,
                "direction": "rx",
            }
        )
        self.assertEqual(review(src)["comparison"], "agree")
        rows[-1].update(start_us=4099, stop_us=4109)
        self.unknown(src)

    def test_whole_response_absent_and_unknown_status(self):
        report = review(example(first=b""))
        self.assertEqual(report["comparison"], "unknown")
        self.assertEqual(report["reason"], "missing_full_reply")
        self.assertEqual(report["retained_fields_comparison"], "different")
        self.assertIsNone(report["axes"][0]["wire"]["status_or"])

    def test_valid_checksum_but_wrong_request_order(self):
        src = example()
        data = src["external"]["bytes"]
        # Swapping two IDs preserves the weak sum checksum.
        data[7]["value"], data[8]["value"] = data[8]["value"], data[7]["value"]
        self.assertEqual(review(src)["reason"], "unexpected_request")

    def test_response_order_is_a_separate_wire_observation(self):
        src = example()
        self.assertTrue(review(src)["wire_first_full_in_request_order"])
        records = [row for row in src["external"]["bytes"] if row["direction"] == "rx"]
        for a, b in zip(records[:16], records[16:32], strict=True):
            a["value"], b["value"] = b["value"], a["value"]
        result = review(src)
        self.assertEqual(result["comparison"], "agree")
        self.assertFalse(result["wire_first_full_in_request_order"])
        self.assertIsNone(
            review(example(first=b""))["wire_first_full_in_request_order"]
        )

    def test_private_input_not_reflected_on_success_or_rejection(self):
        src = example()
        token = "local-evidence-not-for-export"
        src["mcu"].update(capture=token, gate_evidence=token)
        src["external"].update(
            capture=token, sync_evidence=token, direction_evidence=token
        )
        src["external"]["bytes"][0]["annotation"] = token
        for malformed in (False, True):
            if malformed:
                src["external"]["bytes"][3]["direction"] = token
            result = review(src)
            rendered = json.dumps(result)
            self.assertEqual(result["comparison"], "unknown" if malformed else "agree")
            for forbidden in (
                token,
                "window_seq",
                "report_seq",
                "start_us",
                "stop_us",
                "direction_evidence",
                "capture",
                "sync_evidence",
                src["mcu"]["packet"],
            ):
                self.assertNotIn(forbidden, rendered)

    def test_bad_documents_and_noncanonical_payloads(self):
        for data in (None, {}, 42, False, [], {"schema": SCHEMA, "mcu": []}):
            self.unknown(data)
        for field, value in (
            ("packet", " " + example()["mcu"]["packet"]),
            ("report_seq", 107.0),
            ("window_seq", 100.0),
            ("packet", None),
            ("open_us", True),
        ):
            src = example()
            src["mcu"][field] = value
            self.unknown(src)

    def test_missing_evidence_or_reordered_byte_rows(self):
        for field in (
            "sync_evidence",
            "direction_evidence",
            "dropped_bytes",
            "framing_errors",
            "complete",
        ):
            src = example()
            del src["external"][field]
            self.unknown(src)
        src = example()
        data = src["external"]["bytes"]
        data[34]["start_us"] = data[33]["start_us"]
        self.assertEqual(review(src)["reason"], "invalid_byte_timing")
        src = example()
        src["external"]["bytes"][34]["direction"] = "tx"
        self.assertEqual(review(src)["reason"], "unexpected_transmission")
