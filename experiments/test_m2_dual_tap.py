"""In-memory examples only. All clocks, channels and payloads are synthetic."""

import json
from copy import deepcopy
from unittest import TestCase, main

from m2_boot_survey import IDS
from m2_dual_tap import REPLY_SIZE, REQUEST_SIZE, compare
from m2_reply_provenance import HEADER, MASKS, SIZE
from m2_wire_review import SCHEMA, review


def _packet(*values):
    return bytes((255, 255, *values, 255 - (sum(values) % 256)))


def _streams(i):
    """Two clean frames can be three bits away from the same full alarm."""
    frames = []
    for axis in IDS:
        # Vary a synthetic field until bit 2 of the clean checksum is set.
        # This lets two clean alternatives exercise different compensations.
        for position in range(32, 40):
            row = _packet(axis, 12, 0, position, 0, 0, 0, 0, 0, 80, 25, 0, 0)
            if row[-1] & 4:
                break
        frames.append(row)
    clean = b"".join(frames)

    def flip(*changes):
        data = bytearray(clean)
        for offset, bits in changes:
            data[i * REPLY_SIZE + offset] ^= bits
        return bytes(data)

    # ERROR and register 65 each gain 2. One cleared bit of weight 4
    # preserves the low-byte sum. This illustrates ambiguity, not likelihood.
    return {
        "clean": clean,
        "alarm": flip((4, 2), (14, 2), (15, 4)),
        "two_bit_invalid": flip((4, 2), (14, 2)),
        "clean_pwm": flip((9, 4), (15, 4)),
    }


def _scenario(i, near, far, origin):
    meta = {
        "capture": "fixture",
        "epoch": 1,
        "window_seq": 100,
        "report_seq": 107,
        "boot_evidence": "simulated boot",
        "gate_evidence": "simulated gate",
        "binding_evidence": "simulated single window binding",
    }
    mcu = dict(
        **meta,
        slot="first_full_bit1",
        gate="measured_state_collection",
        open_us=100,
        close_us=4100,
        packet=origin,
        continuous_epoch=True,
    )

    def tap(endpoint, rx):
        rows = []
        t = 120
        for d, stream in (("tx", _packet(254, 19, 130, 56, 10, *IDS)), ("rx", rx)):
            for byte in stream:
                rows.append(
                    {
                        "index": len(rows),
                        "start_us": t,
                        "stop_us": t + 10,
                        "value": byte,
                        "direction": d,
                    }
                )
                t += 10
            t += 20
        return dict(
            **meta,
            kind="independent_uart",
            clock="unwrapped_mcu_us",
            sync_evidence="simulated clock",
            direction_evidence="simulated direction",
            relative_error_bound_us=1,
            start_us=10,
            stop_us=4300,
            complete=True,
            dropped_bytes=0,
            framing_errors=0,
            bytes=rows,
            channel=endpoint,
            location_evidence="simulated " + endpoint,
            target_index=i,
            endpoint=endpoint,
        )

    return {
        "schema": SCHEMA,
        "mcu": mcu,
        "external": tap("controller", near),
        "remote": tap("actuator_branch", far),
        "propagation_bound_us": 1,
        "skew_evidence": "simulated bound",
    }


def example(near="alarm", far="alarm", *, target=0):
    """Return two independently allocated streams with a synthetic DQO2 slot."""
    streams = _streams(target)
    p = bytearray(SIZE)
    HEADER.pack_into(p, 0, b"DQO2", 2, bytes(3), 107, 100, 1, 1, 0)
    MASKS.pack_into(p, HEADER.size, 32767, *([0] * 8))
    for k in range(5):
        p[HEADER.size + MASKS.size + len(IDS) * k + target] = 2
    return _scenario(target, streams[near], streams[far], p.hex())


class DualTapTests(TestCase):
    def unknown(self, value):
        r = compare(value)
        self.assertEqual(r["comparison"], "unknown")
        self.assertIsNone(r["near_pair"])
        self.assertIsNone(r["far_pair"])
        self.assertIsNone(r["different_reply_bits"])
        self.assertIsNone(r["different_target_reply_bits"])
        self.assertIsNotNone(r["reason"])
        self.assertFalse(r["hardware_clearance"])
        self.assertFalse(r["real_acceptance"])
        self.assertIsNone(r["root_cause"])

    def test_collisions(self):
        for f in ("clean", "clean_pwm"):
            x = example(far=f)
            self.assertEqual(review(x)["comparison"], "agree")
            y = compare(x)
            self.assertEqual(y["comparison"], "wire_observations_differ")
            self.assertTrue(y["near_pair"])
            self.assertFalse(y["far_pair"])
            self.assertEqual(y["different_reply_bits"], 3)
            self.assertEqual(y["different_reply_bytes"], 3)
            self.assertEqual(y["different_target_reply_bits"], 3)
            self.assertIsNone(y["root_cause"])

    def test_identical_and_latch_mismatch(self):
        x = example()
        untouched = deepcopy(x)
        self.assertEqual(compare(x)["comparison"], "all_observed_fields_agree")
        self.assertEqual(x, untouched)
        self.assertEqual(
            compare(example("clean", "clean"))["comparison"],
            "wire_agrees_latch_differs",
        )
        self.assertEqual(
            compare(example("clean", "alarm"))["controller_vs_latch"], "different"
        )

    def test_non_alarm_payload_change(self):
        x = example()
        rx = [y for y in x["remote"]["bytes"] if y["direction"] == "rx"]
        rx[9]["value"] += 1
        rx[15]["value"] = (rx[15]["value"] - 1) % 256
        y = compare(x)
        self.assertEqual(y["comparison"], "wire_observations_differ")
        self.assertTrue(y["near_pair"] and y["far_pair"])

    def test_corrupt_or_missing(self):
        self.unknown(example(far="two_bit_invalid"))
        self.unknown(example(near="two_bit_invalid"))
        for key in ("remote", "external"):
            for field, value in (
                ("boot_evidence", "other"),
                ("gate_evidence", "other"),
                ("binding_evidence", "other"),
                ("window_seq", 101),
                ("epoch", 2),
                ("clock", "host"),
                ("capture", "other"),
                ("report_seq", 108),
                ("target_index", 1),
                ("target_index", False),
                ("location_evidence", ""),
                ("direction_evidence", ""),
                ("complete", False),
                ("dropped_bytes", 1),
                ("framing_errors", 1),
                ("relative_error_bound_us", -1),
                ("start_us", 100),
                ("endpoint", "unknown"),
            ):
                with self.subTest(key=key, field=field):
                    x = example()
                    x[key][field] = value
                    self.unknown(x)
            x = example()
            del x[key]["bytes"][75]
            self.unknown(x)
            x = example()
            x[key]["bytes"].pop()
            self.unknown(x)

    def test_ambiguous_or_duplicate(self):
        for key in ("channel", "location_evidence"):
            x = example()
            x["remote"][key] = x["external"][key]
            self.unknown(x)
        x = example()
        x["propagation_bound_us"] = 8
        self.unknown(x)
        x = example()
        x["mcu"]["continuous_epoch"] = False
        self.unknown(x)
        for offset in (7, REQUEST_SIZE):
            x = example()
            r = x["remote"]["bytes"]
            length = 1 if offset == 7 else 16
            for a, b in zip(
                r[offset : offset + length],
                r[offset + length : offset + 2 * length],
                strict=True,
            ):
                a["value"], b["value"] = b["value"], a["value"]
            self.unknown(x)
        x = example()
        r = x["external"]["bytes"]
        for a, b in zip(r[23:39], r[39:55], strict=True):
            a["value"] = b["value"]
        self.unknown(x)

    def test_skew(self):
        for offset in (3, 4):
            x = example()
            for row in x["remote"]["bytes"]:
                for key in ("start_us", "stop_us"):
                    row[key] += offset
            if offset == 3:
                self.assertEqual(compare(x)["comparison"], "all_observed_fields_agree")
            else:
                self.unknown(x)
        x = example()
        x["external"]["bytes"][0]["stop_us"] -= 5
        self.unknown(x)

    def test_duplicate_latch_or_extra_bit1_window(self):
        for attempts, duplicate in ((1, 1), (2, 0)):
            x = example()
            p = bytearray.fromhex(x["mcu"]["packet"])
            HEADER.pack_into(
                p, 0, b"DQO2", 2, bytes(3), 107, 100, attempts, attempts, 0
            )
            MASKS.pack_into(
                p, HEADER.size, 32767, 0, 0, duplicate, duplicate, 0, 0, 0, 0
            )
            x["mcu"]["packet"] = p.hex()
            self.unknown(x)

    def test_redaction(self):
        x = example()
        for key in ("mcu", "external", "remote"):
            x[key]["capture"] = "private-reference"
        for valid in (True, False):
            x["remote"]["complete"] = valid
            info = json.dumps(compare(x))
            for k in (
                "private-reference",
                x["mcu"]["packet"],
                "epoch",
                "window_seq",
                "_us",
                "channel",
            ):
                self.assertNotIn(k, info)
        for data in (None, False, {}, [], 1):
            self.unknown(data)

    def test_all_logical_slots(self):
        for i in range(len(IDS)):
            with self.subTest(i=i):
                y = compare(example(far="clean_pwm", target=i))
                self.assertTrue(y["near_pair"])
                self.assertFalse(y["far_pair"])
                self.assertEqual(y["different_target_reply_bits"], 3)
                self.assertEqual(y["controller_vs_latch"], "agree")

    def test_unrelated_axis_payload_delta(self):
        x = example(target=1)
        rows = x["remote"]["bytes"]
        rows[REQUEST_SIZE + 9]["value"] += 1
        checksum = rows[REQUEST_SIZE + REPLY_SIZE - 1]
        checksum["value"] = (checksum["value"] - 1) % 256
        y = compare(x)
        self.assertEqual(y["comparison"], "wire_observations_differ")
        self.assertGreater(y["different_reply_bits"], 0)
        self.assertEqual(y["different_target_reply_bits"], 0)
        self.assertTrue(y["near_pair"] and y["far_pair"])

    def test_wrong_shape_or_reference(self):
        for key in (
            "external",
            "remote",
            "skew_evidence",
            "mcu",
            "propagation_bound_us",
        ):
            x = example()
            del x[key]
            self.unknown(x)
        for k, v in (
            ("propagation_bound_us", True),
            ("propagation_bound_us", -1),
            ("skew_evidence", " "),
            ("schema", "different"),
        ):
            x = example()
            x[k] = v
            self.unknown(x)
        for k, v in (
            ("continuous_epoch", 1),
            ("boot_evidence", ""),
            ("binding_evidence", None),
            ("window_seq", 107),
            ("report_seq", True),
            ("slot", "first_anomaly"),
        ):
            x = example()
            x["mcu"][k] = v
            self.unknown(x)

    def test_impossible_request_and_ambiguous_skew(self):
        x = example()
        for row in x["remote"]["bytes"]:
            row["start_us"] -= 3
            row["stop_us"] -= 3
        self.assertEqual(compare(x)["reason"], "request_order")
        x = example()
        x["propagation_bound_us"] = 8
        self.assertEqual(compare(x)["reason"], "ambiguous_byte_pair")

    def test_prefixed_ff(self):
        x = example()
        rows = x["remote"]["bytes"]
        prefix = rows[0].copy()
        prefix.update(start_us=110, stop_us=120)
        rows.insert(0, prefix)
        for i, row in enumerate(rows):
            row["index"] = i
        self.unknown(x)

    def test_valid_checksum_but_inconsistent_alarm(self):
        for side in ("external", "remote"):
            x = example()
            r = x[side]["bytes"]
            # Remove one of the two status bits and recompute the checksum.
            r[REQUEST_SIZE + 14]["value"] = 0
            checksum = r[REQUEST_SIZE + 15]
            checksum["value"] = (checksum["value"] + 2) % 256
            self.assertEqual(compare(x)["reason"], "unexpected_alarm_pattern")

    def test_metadata_redacted_on_success_and_failure(self):
        for malformed in (False, True):
            x = example()
            token = "private-reference-token"
            for side in ("mcu", "external", "remote"):
                for key in (
                    "capture",
                    "binding_evidence",
                    "gate_evidence",
                    "boot_evidence",
                ):
                    x[side][key] = token
            x["external"]["channel"] = token
            x["external"]["bytes"][0]["comment"] = token
            if malformed:
                x["remote"]["channel"] = token
            y = compare(x)
            self.assertEqual(y["comparison"] == "unknown", malformed)
            self.assertNotIn(token, json.dumps(y))
            self.assertFalse(y["external_provenance_verified"])
            self.assertIsNone(y["request_ownership"])
            self.assertIsNone(y["power_integrity"])
            self.assertFalse(y["physical_emitter_verified"])
            self.assertFalse(y["hardware_clearance"])
            self.assertFalse(y["real_acceptance"])


if __name__ == "__main__":
    main()
