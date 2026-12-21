"""Fabricated counters, no hardware."""

import unittest
from unittest.mock import Mock

import m2_router_timing as timing
from test_m2_router_pair import sample


def packet(count, rows):
    head = timing.HEADER.pack(b"M2A1", 7, 8, 1000000, count, rows[-1][0], b"A" * 26)
    return head + b"".join(timing.ROW.pack(*r) for r in rows)


def sparse(count, ids):
    return timing.HEADER.pack(
        b"M2A2", 7, 8, 1000000, count, count, b"A" * 26
    ) + b"".join(
        timing.ROW.pack(i, 256, 10 * i, i, 10 * i + 1, 10 * i + 2, 10 * i + 3, 6)
        for i in ids
    )


class Timing(unittest.TestCase):
    def test_probe_once_no_fallback(self):
        bridge = Mock()
        reply = sample(10) | {"m2_ack_v2": sparse(10, [])}
        bridge.call.return_value = reply
        before = timing.preflight(bridge)
        bridge.call.assert_called_once_with(
            "$/serial/stats", "m2_ack_v2", "", timeout=0.2
        )
        self.assertEqual(timing.check_preflight(before), (10, 10))
        self.assertNotIn(timing.PREFLIGHT, reply)
        self.assertNotIn("m2_ack_v2", before)
        for bad in (
            sample(10),
            None,
            reply | {"m2_ack_v1": b""},
            reply | {timing.PREFLIGHT: ""},
            reply | {"m2_ack_v2": sparse(10, [1])},
            reply | {"m2_ack_v2": sparse(11, [])},
            reply | {"m2_ack_v2": b"M2A1" + sparse(10, [])[4:]},
            sample(10, 2000000) | {"m2_ack_v2": sparse(10, [])},
        ):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                bridge.call.reset_mock()
                bridge.call.return_value = bad
                timing.preflight(bridge)
            bridge.call.assert_called_once()
        bridge.call.reset_mock()
        bridge.call.side_effect = TimeoutError
        with self.assertRaises(TimeoutError):
            timing.preflight(bridge)
        bridge.call.assert_called_once()

    def test_preflight_changed_or_regressed(self):
        before = sample(10) | {timing.PREFLIGHT: sparse(10, []).hex()}
        tail = timing.HEADER.pack(b"M2A2", 7, 8, 1000000, 11, 9, b"A" * 26)
        with self.assertRaisesRegex(ValueError, "regressed"):
            timing.decode(tail, before, sample(11), need=[])
        bridge = Mock()
        for value in (None, "", sparse(11, []).hex(), sparse(10, []).hex().upper()):
            with self.assertRaises(ValueError):
                timing.read_history(bridge, before | {timing.PREFLIGHT: value}, [])
        bridge.call.assert_not_called()

    def test_sparse_history(self):
        attempts = [
            {"snapshot": {"acknowledged": i, "sent": 4}, "channel": 1}
            for i in range(1, 481, 5)
        ]
        need = timing.requested(attempts)
        self.assertEqual(need, list(range(1, 481)))
        last = sample(timing.HISTORY)
        rows = timing.decode(sparse(timing.HISTORY, need), sample(1), last, need=need)
        self.assertEqual(sorted(rows), need)
        for bad in (need[::-1], need[1:], need + [481], [1] * 480):
            with self.assertRaises(ValueError):
                timing.decode(sparse(timing.HISTORY, need), sample(1), last, need=bad)
        with self.assertRaises(ValueError):
            timing.decode(
                sparse(timing.HISTORY + 1, [1]),
                sample(1),
                sample(timing.HISTORY + 1),
                need=[1],
            )
        with self.assertRaises(ValueError):
            timing.requested(attempts + [attempts[0]])
        self.assertEqual(
            timing.requested(
                [
                    {"snapshot": None},
                    {"snapshot": {"acknowledged": 1, "sent": 0, "queued": 4}},
                ]
            ),
            [1],
        )

    def test_shortest_retention_counts_commits_not_pending_or_wall_time(self):
        n = timing.HISTORY
        for committed, remaining in ((n - 1, 1), (n, 0)):
            raw = bytearray(sparse(committed, [1, 2]))
            raw[16:24] = (committed + 4).to_bytes(8, "little")
            _, info = timing.history_coverage(
                bytes(raw), sample(1), sample(committed + 4), [1, 2]
            )
            self.assertEqual(info["pending"], 4)
            self.assertEqual(info["commits_before_overwrite"], remaining)
            self.assertEqual(info["first_overwrite_at"], n + 1)
        with self.assertRaisesRegex(ValueError, "history coverage"):
            timing.history_coverage(sparse(n + 1, [1]), sample(1), sample(n + 1), [1])
        _, info = timing.history_coverage(
            sparse(n + 1, []), sample(1), sample(n + 1), []
        )
        self.assertEqual(info["first_possible"], 2)
        self.assertIsNone(info["oldest_requested"])
        self.assertIsNone(info["commits_before_overwrite"])

    def test_sparse_response_missing(self):
        bridge = Mock()
        bridge.call.return_value = sample(2)
        with self.assertRaises(ValueError):
            timing.read_history(bridge, sample(1), [])
        bridge.call.assert_called_once_with(
            "$/serial/stats", "m2_ack_v2", "", timeout=0.2
        )

    def setUp(self):
        self.rows = [
            (1, 256, 1, 2, 11, 12, 19, 6),
            (2, 6, 10, 2, 11, 12, 19, 6),
            (3, 7, 18, 3, 21, 22, 25, 7),
        ]
        self.first, self.last = sample(1), sample(4)

    def test_cumulative(self):
        raw = packet(4, self.rows)
        bridge = Mock()
        bridge.call.return_value = self.last | {"m2_ack_v1": raw}
        self.assertEqual(timing.read(bridge)["m2_ack_v1"], raw)
        bridge.call.assert_called_once_with("$/serial/stats", "m2_ack_v1", timeout=0.2)
        decoded = timing.decode(raw, self.first, self.last)
        a = {
            "channel": 0,
            "reason": 3,
            "seq": 3010,
            "index": 2,
            "oldest_sent": 3,
            "snapshot": {"acknowledged": 2, "sent": 1},
        }
        (hit,) = timing.correlate(decoded, [a])
        self.assertEqual(
            (hit["segment"], hit["through"], hit["accept_to_ack_ns"]), (3, 3, 3)
        )
        for n, k in [(1, 1), (2, 2)]:
            with self.assertRaises(ValueError):
                timing.correlate(
                    decoded, [a | {"snapshot": {"acknowledged": n, "sent": k}}]
                )

    def test_unsent_is_not_slow_ack(self):
        rows = timing.decode(packet(4, self.rows), self.first, self.last)
        attempt = {"channel": 0, "seq": 3033, "index": 1, "reason": 3}
        for state, expected in [
            (None, "unknown"),
            ({"acknowledged": 2, "sent": 0, "queued": 3}, "queued_only"),
            ({"acknowledged": 2, "sent": 0, "queued": 0}, "empty"),
        ]:
            (item,) = timing.correlate(rows, [attempt | {"snapshot": state}])
            self.assertEqual(item["state"], expected)
            self.assertNotIn("ack_to_write_ns", item)

    def test_retain_tail(self):
        rows = [
            (i, 1, 10 * i, i, 10 * i + 1, 10 * i + 2, 10 * i + 3, 8)
            for i in range(2, 1025)
        ]
        trace = timing.decode(packet(1025, rows), sample(1), sample(1025))
        self.assertEqual((min(trace), max(trace)), (2, 1024))
        with self.assertRaises(ValueError):
            timing.decode(packet(1025, rows[1:]), sample(1), sample(1025))
        with self.assertRaises(ValueError):
            timing.correlate(trace, [{"snapshot": {"acknowledged": 1, "sent": 1}}])

    def test_inconsistent(self):
        blob = packet(4, self.rows)
        for pos in (0, 4, 8, 12, 16, 24, 32):
            bad = bytearray(blob)
            bad[pos] ^= 1
            with self.subTest(pos=pos), self.assertRaises(ValueError):
                timing.decode(bytes(bad), self.first, self.last)
        for bad in (blob[:-1], blob[:-64], blob + blob[-64:]):
            with self.assertRaises(ValueError):
                timing.decode(bad, self.first, self.last)
        for i, k, v in (
            (1, 0, 1),
            (0, 1, 0),
            (0, 2, 12),
            (0, 3, 3),
            (1, 4, 12),
            (1, 7, 7),
            (2, 2, 10),
            (2, 4, 18),
            (2, 5, 20),
            (2, 6, 21),
            (2, 7, 9),
        ):
            rows = [list(r) for r in self.rows]
            rows[i][k] = v
            with self.subTest(row=i, col=k), self.assertRaises(ValueError):
                timing.decode(packet(4, rows), self.first, self.last)


class SentSpan(unittest.TestCase):
    def test_partial_final_group_and_distinct_pause(self):
        rows = [(1, 256, 1, 2, 4, 5, 6, 6), (2, 6, 3, 2, 4, 5, 6, 6),
                (3, 8, 8, 4, 10, 100, 105, 4)]
        raw = sparse(4, []) + b"".join(timing.ROW.pack(*r) for r in rows)
        attempt = dict(channel=0, reason=3, seq=3000, index=1, oldest_sent=1,
                       snapshot=dict(acknowledged=0, sent=3))
        decoded = timing.decode(raw, sample(1), sample(4), need=[1, 2, 3])
        (hit,) = timing.correlate(decoded, [attempt])
        span = hit["sent_span"]
        self.assertEqual(hit["ack_to_write_ns"], 1)
        self.assertEqual(span["last_segment"], 3)
        self.assertEqual(span["bytes"], 270)
        self.assertEqual(span["first_accept_to_last_write_end_ns"], 104)
        self.assertEqual([(r["through"], r["ack_to_write_ns"], r["credit"])
                          for r in span["acks"]], [(2, 1, 6), (4, 90, 4)])

    def test_sparse_record_cannot_cross_completed_cut(self):
        before = sample(10) | {timing.PREFLIGHT: sparse(10, []).hex()}
        for through in (10, 11):
            raw = sparse(12, []) + timing.ROW.pack(9, 6, 1, through, 2, 3, 4, 8)
            if through == 10:
                timing.decode(raw, before, sample(12), need=[9])
            else:
                with self.assertRaisesRegex(ValueError, "crosses preflight"):
                    timing.decode(raw, before, sample(12), need=[9])
