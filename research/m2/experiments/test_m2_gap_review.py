"""Retrospective traces made entirely in memory. No archive or socket required."""

import json
import os
import struct
import unittest
from contextlib import ExitStack
from unittest.mock import patch

if __package__:
    from . import m2_gap_review as review
else:
    import m2_gap_review as review

gap = review.gap
TAG = "abcd" * 8


def rows(records):
    return "".join(",".join(map(str, r)) + "\n" for r in records).encode()


def sample():
    # Two primaries, same poll and same recv. The first write ends
    # exactly before the second primary. The first wire transfer begins
    # before that send returns. MCU and native clocks have unrelated units.
    peer = [
        (1, 3007, 200, 1, 0, 0, 0, 0),
        (1, 3008, 300, 2, 0, 0, 0, 0),
        (2, 0, 564, 301, 320, 3, 4, 0),
        (3, 0, 282, 5, 7, 0, 0, 0),
        (4, 1, 0, 266, 0, 0, 0, 0),
        (4, 2, 266, 282, 0, 0, 0, 0),
        (3, 282, 282, 80_000_007, 80_000_009, 0, 0, 0),
        (4, 3, 282, 548, 0, 0, 0, 0),
        (4, 4, 548, 564, 0, 0, 0, 0),
    ]
    pace = [(5, 0, 564, 6, 80_000_006, 80_000_007, 80_000_008, 100)]
    pace.extend(r for r in peer if r[0] == 4)

    def window(r):
        return rows(
            [("M2G1", TAG, 512, 128, 1, 1, len(r), 4), ("hit", 3008, 0, len(r)), *r]
        )

    q = [
        ["duck_state", 3007, 190, 1000, 1100, True],
        ["duck_state", 3008, 290, 20_001_000, 20_001_100, True],
    ]
    mcu = []
    for i, (_, seq, t, *_) in enumerate(q):
        mcu += [
            ("tick", t, seq, t, t, 0, 0, 0, 1, 1),
            (
                "try",
                t + 1,
                seq,
                0,
                1,
                1024 - 512 * i,
                2 * i,
                0,
                8,
                0,
                0,
                0,
                0,
                0,
                262,
                t + 5,
            ),
        ]
    mcu.append(("summary", *([0] * 15), 2000000, 10000))
    wire = [
        ("wire", "to_go", 100, 100, 101 + i, 102 + i, 1, i, 0, 4, size)
        for i, size in enumerate([256, 6] * 2)
    ]
    wire.append(("wire", "to_cpp", 200, 200, 201, 204, 1, 0, 4, 4, 30))
    data = {
        "method": "duck_state",
        "case": "baseline",
        "queue_trace": True,
        "incident": True,
        "shadow_load": True,
        "sustain": 1,
        "pacer_exit": 0,
        "rate": 2000000,
        "gap_trace": {"tag": TAG, "hits": 1, "lost": 0},
    }
    return data, {
        "queue.json": json.dumps(q).encode(),
        "mcu.csv": rows(mcu),
        "peer.gaps": window(peer),
        "pace.gaps": window(pace),
        "router.log": b"relay final rate=2000000 switches=1 failures=0 rx_errors=0 retrans=0 rx_bytes=524 tx_acked=0",
        "pace.log": rows(wire),
    }


class Snapshots(unittest.TestCase):
    def test_two_clocks_split_writes_and_merged_read(self):
        result = review.analyze(*sample())
        self.assertFalse(result["eligible_for_acceptance"])
        (event,) = result["observations"]
        self.assertTrue(event["control"] and event["gap"])
        self.assertEqual(event["skipped"], 0)
        self.assertEqual(event["prior"]["read_wait_min_us"], 80_000)
        self.assertEqual(event["current"]["read_wait_min_us"], 0)
        self.assertGreater(event["current"]["write_wait_us"], 79_999)
        self.assertEqual(event["current"]["poll_wait_us"], 1)

    def test_boundaries_cannot_move_together_without_evidence(self):
        for name, old, new in [
            ("peer.gaps", TAG, "a" * 32),
            ("peer.gaps", "512,128,1,1", "512,128,2,1"),
            ("pace.gaps", "hit,3008", "hit,3009"),
            ("peer.gaps", "1,3007,200", "1,3007,190"),
            ("peer.gaps", "4,3,282", "4,3,283"),
            ("pace.gaps", "4,3,282", "4,3,283"),
            ("peer.gaps", "3,282,282", "3,281,283"),
            ("pace.gaps", "80000008,100", "80000008,101"),
            ("pace.log", "1,0,4,4,30", "1,0,3,4,30"),
            ("mcu.csv", "3008,0,1,512,2", "3008,0,1,512,3"),
            ("mcu.csv", "summary,", "missing,"),
            ("queue.json", "3007, 190", "3007, 191"),
        ]:
            with self.subTest(key=name, old=old):
                d, f = sample()
                self.assertIn(old.encode(), f[name])
                f[name] = f[name].replace(old.encode(), new.encode())
                with self.assertRaises(ValueError):
                    review.analyze(d, f)

    def test_no_acceptance_for_missed_request_or_mixed_modes(self):
        for key, value in [("lost", 1), ("hits", 0), ("tag", ""), ("hits", True)]:
            d, f = sample()
            d["gap_trace"][key] = value
            with self.subTest(key=key), self.assertRaises(ValueError):
                review.analyze(d, f)
        for option in ["sensor_replay", "ingress", "pool_diagnostic"]:
            d, f = sample()
            d[option] = True
            with self.assertRaises(ValueError):
                review.analyze(d, f)

    def test_overlap_requires_identical_samples(self):
        _, files = sample()
        header, body = files["peer.gaps"].split(b"\n", 1)
        header = header.replace(b"128,1,1", b"128,2,2")
        second = body.replace(b"3008,0,9", b"3009,0,9")
        data = header + b"\n" + body + second
        review.read_windows(data, TAG, [3008, 3009], "peer")
        with self.assertRaisesRegex(ValueError, "overlap"):
            review.read_windows(
                data.replace(second, second.replace(b"3007,200", b"3007,201")),
                TAG,
                [3008, 3009],
                "peer",
            )

    def test_bounded_trigger_count(self):
        q = [
            ["duck_state", 3000 + i * 2, 30 + i, 100 + i, 102 + i, True]
            for i in range(130)
        ]
        with self.assertRaisesRegex(ValueError, "overflow"):
            review.hits(json.dumps(q), 190000)

    def test_pipe_failures_are_counted(self):
        with ExitStack() as stack:
            w = gap.Watch(stack, None)
            w(3007, 1)
            w(3008, 10)
            w(3009, 10 + gap.THRESHOLD - 1)
            w(3011, 10 + gap.THRESHOLD)
            w(3012, 10 + 2 * gap.THRESHOLD)
            for fd in w.reader.values():
                os.set_blocking(fd, False)
                self.assertEqual(os.read(fd, 64), struct.pack("=III", 3008, 3011, 3012))
            with patch.object(gap.os, "write", side_effect=BlockingIOError):
                w(3014, 11 + 2 * gap.THRESHOLD)
            self.assertEqual(w.report(), {"tag": w.tag, "hits": 4, "lost": 2})
