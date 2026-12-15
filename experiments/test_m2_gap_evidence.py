"""Synthetic cold-session delivery records including a sequence wrap."""

import unittest

from m2_gap_evidence import correlate, match


def records():
    states = []
    frames = []
    for i, seq in enumerate((2**32 - 7, 42)):
        raw = {
            "mode": "shadow",
            "mcu_seq": seq,
            "enabled": False,
            "arming": False,
            "mcu_runtime": {"bridge_ready_us": 900, "servo_writes": 0},
            "bad_frames": 0,
            "sequence_gaps": i,
            "mcu_report_drops": 0,
            "mcu_overruns": 0,
        }
        setup = {"session": "synthetic", "events": [{"seq": seq, "epoch": 5}]}
        gap = {
            "epoch": 5,
            "missing": 1,
            "powered": [False, False],
            "before": 2**32 - 1,
            "after": 1,
            "host_delta_us": 20200,
            "sample_delta_us": 20000,
        }
        states.append({"raw": raw, "setup": setup, "recent_gaps": [gap] if i else []})
        frames.append(
            {
                "version": 4,
                "seq": seq - 3,
                "delivery": {
                    "last_rejected": 0,
                    "skipped": 0,
                    "offline": 0,
                    "rejected": i,
                    "write_lock": 0,
                    "link_lock": 0,
                    "session": 0,
                    "short_write": 0,
                    "attempted": 2 * i,
                    "capacity": 2 * i,
                    "recovered": i,
                },
            }
        )
    return states, frames


class DeliveryEvidence(unittest.TestCase):
    def test_match_includes_wrap_but_no_servo_inference(self):
        r = correlate(*records())
        self.assertTrue(r["matched_one_missing_report"])
        self.assertIsNone(r["retry_failure_reason"])
        self.assertIsNone(r["missing_servo_status"])
        self.assertFalse(r["hardware_clearance"])
        self.assertFalse(r["real_acceptance"])

    def test_incomplete_archive(self):
        for x in (None, {}, {"end": {}}, {"end": {}, "last": {"packet": "00"}}):
            with self.assertRaises(ValueError):
                match(x, x)

    def test_ambiguous_or_inconsistent_records(self):
        for k, bad in (
            ("recovered", 0),
            ("session", 1),
            ("write_lock", 1),
            ("last_rejected", 2),
            ("last_rejected", False),
            ("capacity", 3),
            ("short_write", 1),
            ("attempted", True),
            ("skipped", 1),
            ("offline", 1),
            ("rejected", 2),
        ):
            s, f = records()
            f[1]["delivery"][k] = bad
            with self.assertRaises(ValueError):
                correlate(s, f)

    def test_cross_session_and_missing_or_powered_neighbor(self):
        for k, v in (
            ("session", "other"),
            ("epoch", 0),
            ("missing", 2),
            ("powered", [0, 0]),
            ("powered", [True, False]),
            ("after", 2),
            ("sequence_gaps", 2),
            ("mcu_seq", 0),
            ("mcu_report_drops", 1),
            ("host_delta_us", 0),
            ("sample_delta_us", -1),
        ):
            s, f = records()
            side = s[1]
            field = next(
                x
                for x in [side["raw"], side["setup"], side["recent_gaps"][0]]
                if k in x
            )
            field[k] = v
            with self.assertRaises(ValueError):
                correlate(s, f)
