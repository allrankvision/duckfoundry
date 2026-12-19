"""Offline causal-bound tests. All samples and dispatches are synthetic."""

import unittest
from copy import deepcopy

from m2_posture_tx_audit import U32, audit


def fb(i, q, *, lag=500, offset=0, epoch=7):
    sample = (i * 10_000 - 15_000) % U32
    return {
        "kind": "feedback",
        "epoch": epoch,
        "command_seq": q,
        "ns": 3_000_000 + i * 10_000_000 + offset,
        "seq": (i - 1) % U32,
        "sample_us": sample,
        "imu_us": (sample - lag) % U32,
        "imu_ok": True,
    }


def tx(q, send, returned=None):
    return {
        "kind": "posture_tx",
        "epoch": 7,
        "command_seq": q,
        "send_ns": send,
        "ns": returned if returned is not None else send + 100_000,
    }


def check(records):
    return audit(records, session="test")


class CausalTest(unittest.TestCase):
    def test_source_link_does_not_create_or_shorten_an_ack(self):
        first = fb(0, U32 - 1)
        cmd = tx(0, 4_000_000)
        events = [first, cmd, fb(1, U32 - 1), tx(1, 14_000_000), fb(2, 1)]
        legacy = check(events)
        self.assertNotIn("tx_without_source_feedback", legacy)
        self.assertNotIn("tx_with_source_feedback", legacy)
        cmd["source_feedback"] = {
            k: first[k] for k in ("seq", "sample_us", "imu_us", "command_seq")
        }
        result = check(events)
        self.assertEqual(result["bounds"], legacy["bounds"])
        self.assertEqual(result["tx_with_source_feedback"], 1)
        self.assertEqual(result["tx_without_source_feedback"], 1)
        self.assertEqual({k: result[k] for k in legacy}, legacy)
        self.assertEqual(result["tx_acked"], 1)
        self.assertEqual(result["superseded_tx"], 1)

    def test_reject_mismatched_incomplete_or_reused_source(self):
        first = fb(0, 0)
        ref = {k: first[k] for k in ("seq", "sample_us", "imu_us", "command_seq")}
        invalid = [None, [], dict(ref, extra=0)]
        for key, value in ref.items():
            invalid.append({k: v for k, v in ref.items() if k != key})
            for v in (False, U32, (value + 1) % U32):
                invalid.append({**ref, key: v})
        for source in invalid:
            command = dict(tx(1, 4_000_000), source_feedback=source)
            with (
                self.subTest(source=source),
                self.assertRaisesRegex(ValueError, "source feedback"),
            ):
                check([first, command])
        with self.assertRaisesRegex(ValueError, "source feedback"):
            check([first, fb(1, 0), dict(tx(1, 14_000_000), source_feedback=ref)])

    def test_first_ack_and_retention_are_different(self):
        events = [fb(0, 7), tx(8, 4_000_000, 12_900_000), fb(1, 8), fb(2, 8)]
        copy = deepcopy(events)
        result = check(events)
        self.assertEqual(events, copy)
        self.assertEqual(result["tx_acked"], 1)
        self.assertFalse(result["hardware_clearance"])
        self.assertFalse(result["provenance_authenticated"])
        self.assertFalse(result["real_acceptance"])
        a, b, c = result["bounds"]
        self.assertIsNone(a["sample_upper_us"])
        self.assertEqual(b["sample_upper_us"], 9000)
        self.assertIsNone(b["sample_and_imu_upper_us"])
        self.assertEqual(c["sample_and_imu_upper_us"], 19000)
        self.assertNotIn("transport_us", b)

    def test_imu_strictly_after_ack_and_counter_wrap(self):
        events = [
            fb(0, U32 - 2),
            tx(U32 - 1, 4_000_000),
            fb(1, U32 - 1),
            tx(0, 14_000_000),
            fb(2, 0, lag=10_000),
            fb(3, 0, lag=10_000),
            fb(4, 0),
        ]
        _a, _b, c, d, e = check(events)["bounds"]
        self.assertIsNone(c["sample_and_imu_upper_us"])
        self.assertEqual(c["sample_upper_us"], 9000)
        self.assertEqual(d["joint_anchor_command"], U32 - 1)
        self.assertEqual(d["sample_and_imu_upper_us"], 29000)
        self.assertEqual(e["joint_anchor_command"], 0)

    def test_notify_return_cannot_shorten_age(self):
        # Same host send and receipt, different scheduler delay in notify.
        for returned in (4_200_000, 12_999_999):
            q = check([fb(0, 1), tx(2, 4_000_000, returned), fb(1, 2)])["bounds"][-1]
            self.assertEqual(q["sample_upper_us"], 9000)

    def test_dropped_transmissions_gaps_and_missing_acks(self):
        events = [
            fb(0, 1),
            tx(2, 4_000_000),
            tx(5, 5_000_000),
            fb(1, 5),
            fb(2, 6),
            tx(7, 24_000_000),
            fb(3, 6),
        ]
        out = check(events)
        self.assertEqual(
            [
                out[k]
                for k in (
                    "tx_logged",
                    "tx_acked",
                    "unknown_ack_changes",
                    "superseded_tx",
                    "pending_tx",
                )
            ],
            [3, 1, 1, 1, 1],
        )
        self.assertEqual(out["bounds"][1]["sample_upper_us"], 8000)
        self.assertIsNone(out["bounds"][2]["sample_upper_us"])
        self.assertIsNone(out["bounds"][3]["sample_upper_us"])

    def test_retained_ack_cannot_refresh_expiry(self):
        events = [fb(0, 1), tx(2, 8_000_000)] + [fb(i, 2) for i in range(1, 11)]
        data = check(events)["bounds"]
        self.assertEqual(data[7]["sample_and_imu_upper_us"], 65000)
        self.assertEqual(data[8]["sample_upper_us"], 75000)
        self.assertIsNone(data[8]["sample_and_imu_upper_us"])
        self.assertEqual(data[10]["sample_upper_us"], 95000)

    def test_round_up_host_nanoseconds(self):
        events = [fb(0, 1), tx(2, 8_000_001)] + [fb(i, 2) for i in range(1, 9)]
        last = check(events)["bounds"][-1]
        self.assertEqual(last["sample_upper_us"], 75000)
        self.assertIsNone(last["sample_and_imu_upper_us"])

    def test_gaps_discontinuity_duplicate_and_unordered_commands(self):
        a = fb(0, 1)
        b = tx(2, 4_000_000)
        c = fb(1, 2)
        for bad in (
            [],
            [b, c],
            [a, tx(1, 4_000_000), c],
            [a, b, tx(2, 5_000_000), c],
            [a, b, fb(2, 2)],
            [a, b, dict(c, epoch=9)],
            [a, b, dict(c, session="other")],
            [a, b, c, fb(2, 1)],
            [a, b, c, fb(2, 2, offset=65_000_000)],
            [a, b, dict(c, sample_us=a["sample_us"])],
            [a, b, dict(c, seq=True)],
            [a, b, dict(c, transport_us=0)],
            [a, dict(b, send_ns=False), c],
            [a, dict(b, send_ns=4_200_000), c],
            [a, dict(b, command_seq=-1), c],
            [a, dict(b, send_ns=1000), c],
            [a, dict(b, ns=c["ns"]), c],
        ):
            with self.assertRaises(ValueError):
                check(bad)
        with self.assertRaises(ValueError):
            audit([a, b, c], session="")

    def test_unusable_imu_never_inherits_sample_bound(self):
        for bad in (
            dict(fb(2, 2), imu_ok=False),
            fb(2, 2, lag=-1),
            fb(2, 2, lag=75_000),
        ):
            x = check([fb(0, 1), tx(2, 4_000_000), fb(1, 2), bad])["bounds"][-1]
            self.assertIsNotNone(x["sample_upper_us"])
            self.assertIsNone(x["sample_and_imu_upper_us"])

    def test_instrumentation_missing(self):
        stream = [fb(0, 1), dict(tx(2, 4_000_000), kind="submit"), fb(1, 2), fb(2, 2)]
        self.assertTrue(
            all(x["sample_upper_us"] is None for x in check(stream)["bounds"])
        )
