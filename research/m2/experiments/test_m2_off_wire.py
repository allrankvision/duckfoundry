"""Synthetic byte traces. No serial interface."""

import unittest

from m2_off_reply import YAW, replay
from m2_off_wire import IDS, review


def packet(*body):
    return bytes([255, 255, *body, 255 - sum(body) % 256])


def sample():
    return {
        "kind": "synthetic",
        "clock": "unwrapped_mcu_us",
        "capture": "test",
        "epoch": 1,
        "window_seq": 1,
        "direction_evidence": "model",
        "sync_evidence": "model",
        "episode_evidence": "model",
        "tail_evidence": "model",
        "complete": True,
        "dropped_bytes": 0,
        "framing_errors": 0,
        "relative_error_bound_us": 2,
        "start_us": 0,
        "stop_us": 100000,
        "bytes": [],
    }


def add(r, direction, data, at=None):
    rows = r["bytes"]
    if at is None:
        at = rows[-1]["stop_us"] + 20 if rows else 100
    for v in data:
        rows.append(
            {
                "index": len(rows),
                "start_us": at,
                "stop_us": at + 10,
                "value": v,
                "direction": direction,
            }
        )
        at += 10


def mixed():
    r = sample()
    for sid in IDS:
        add(r, "tx", packet(254, 4, 3, 40, 0))
        add(r, "tx", b"\xff" + packet(sid, 4, 2, 40, 1))
        add(r, "rx", packet(sid, 3, 0, 0))
        add(r, "tx", packet(sid, 5, 3, 50, 5, 10))
        add(r, "tx", packet(sid, 4, 2, 50, 2))
        add(r, "rx", packet(sid, 4, 0, 5, 10))
        add(r, "tx", packet(254, 19, 130, 56, 10, *IDS))
        for axis in IDS:
            add(r, "rx", packet(axis, 12, 0, *([0] * 10)))
    return r


def traces():
    groups = {}
    for row in replay(True).splitlines():
        scenario, sid, us, direction, data = row.split()
        group = groups.setdefault(int(scenario), {})
        events = group.setdefault(int(sid), [])
        t = int(us)
        # Give the broadcast a separate slot. Scenario 11 is pre-query.
        at = 100 if not events else 220 if direction == "rx" and not t else 350 + t
        events.append((at, direction, bytes.fromhex(data)))
    for case, axes in groups.items():
        record = sample()
        for i, events in enumerate(axes.values()):
            for at, direction, data in sorted(events):
                add(record, direction, data, at + 5000 * i)
        yield case, record


class Wire(unittest.TestCase):
    @unittest.skipUnless(YAW.is_dir(), "local archive")
    def test_encoder(self):
        expected = [
            "missing",
            "single_zero",
            "nonzero",
            "conflict",
            "conflict",
            "conflict",
            "conflict",
            "conflict",
            "anomaly",
            "anomaly",
            "anomaly",
            "anomaly",
            "multiple",
            "conflict",
            "multiple",
            "anomaly",
        ]
        records = dict(traces())
        self.assertEqual(set(records), set(range(16)))
        for case, r in records.items():
            with self.subTest(case=case):
                report = review(r)
                self.assertEqual(len(report["off_us"]), 15)
                self.assertFalse(report["problems"])
                self.assertEqual(
                    [a["observation"] for a in report["axes"].values()],
                    [expected[case]] * 15,
                )
                self.assertFalse(report["hardware_clearance"])

    def test_gain_and_state(self):
        r = mixed()
        self.assertEqual(
            {v["observation"] for v in review(r)["axes"].values()}, {"single_zero"}
        )
        add(r, "rx", packet(10, 3, 0, 1))
        axis = review(r)["axes"][10]
        self.assertEqual(axis["observation"], "conflict")
        self.assertEqual(axis["issues"][0][0], "unmatched")

    def test_unknown_and_rearm(self):
        r = mixed()
        add(r, "tx", packet(254, 4, 3, 40, 1))
        add(r, "rx", packet(45, 3, 0, 0))
        report = review(r)
        self.assertEqual(
            [p[0] for p in report["problems"]], ["unexpected_command", "unknown_source"]
        )
        self.assertFalse(report["hardware_clearance"])

    def test_integrity(self):
        for key, value in [
            ("complete", False),
            ("dropped_bytes", 1),
            ("epoch", True),
            ("tail_evidence", ""),
            ("stop_us", 999),
        ]:
            r = mixed()
            r[key] = value
            self.assertIn("invalid", review(r))
        for field, value in [
            ("direction", "rx"),
            ("index", 123),
            ("start_us", 0),
            ("value", 99),
        ]:
            r = mixed()
            r["bytes"][4][field] = value
            self.assertIn("invalid", review(r))
        r = mixed()
        r["bytes"].pop()
        self.assertIn("invalid", review(r))
        r = mixed()
        r["relative_error_bound_us"] = 20
        self.assertEqual(review(r)["axes"][10]["observation"], "anomaly")
