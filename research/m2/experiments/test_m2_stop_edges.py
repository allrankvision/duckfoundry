"""Simulated external transitions. No device interface."""

import hashlib
import unittest

import m2_stop_edges as edges


def fixture(events=(), end=3_010_002, error=2, *, rx=False, board=None):
    header = edges.HEADER + (["reply_rx"] if rx else [])
    if board:
        header = header + edges.SUPPLIES[board]
    state = dict.fromkeys(header[2:], "1")
    state.update(trigger="0", progress="0")
    lines = [",".join(header)]

    def emit(t, changes):
        state.update(changes)
        lines.append(",".join([str(len(lines) - 1), str(t + 100), *state.values()]))

    emit(-100, {})
    for t, changes in events:
        if t < 0:
            emit(t, changes)
    emit(0, {"trigger": "1"})
    for t, changes in events:
        if t >= 0:
            emit(t, changes)
    emit(end, {})
    raw = ("\n".join(lines) + "\n").encode()
    return raw, {
        **({"rx_mode": "reply_only"} if rx else {}),
        "kind": "synthetic",
        "clock": "observer_us",
        "capture": "fault-1",
        "trigger_evidence": "injected",
        "channel_map": "model",
        "calibration": "model",
        "tail_evidence": "model",
        "relative_error_bound_us": error,
        "complete": True,
        "lost_edges": 0,
        "rows": len(lines) - 1,
        "end_us": end + 100,
        "sha256": hashlib.sha256(raw).hexdigest(),
    }


OFF = dict.fromkeys(edges.HEADER[6:], "0")


class StopEdges(unittest.TestCase):
    def test_blocked_before_broadcast(self):
        high = edges.review(*fixture())
        low = edges.review(*fixture([(10000, OFF)]))
        for key in ("progress", "tx", "support"):
            self.assertEqual(high[key], low[key])
        self.assertTrue(all(c["state"] == "still_high" for c in high["axes"].values()))
        self.assertIsNone(high["joint"])
        self.assertEqual(low["joint"]["last_fall_bounds_us"], [9998, 10002])
        self.assertTrue(low["all_fell_and_low_3s"])
        for r in (high, low):
            self.assertFalse(
                r["hardware_clearance"]
                or r["physical_release_verified"]
                or r["independent_stop_verified"]
            )

    def test_pretrigger_ambiguity(self):
        for offset in (-3, -2, -1):
            r = edges.review(
                *fixture(
                    [
                        (-10, {"support": "0", "output_10": "0"}),
                        (offset, {"support": "1", "output_10": "1"}),
                        (10000, OFF),
                    ]
                )
            )
            self.assertEqual(r["support_high_throughout"], offset < -2)
            self.assertEqual(r["all_fell_and_low_3s"], offset < -2)

    def test_support_and_activity(self):
        r = edges.review(
            *fixture(
                [
                    (50, {"progress": "1", "tx": "0"}),
                    (10000, OFF),
                    (11000, {"support": "0", "tx": "1"}),
                    (11001, {"support": "1"}),
                ]
            )
        )
        self.assertFalse(r["support_high_throughout"])
        self.assertTrue(r["all_fell_and_low_3s"])
        self.assertEqual(r["progress"]["quiet_tail_min_us"], 3009950)
        self.assertEqual(r["tx"]["quiet_tail_min_us"], 2999000)

    def test_each_channel(self):
        for sid in edges.IDS:
            key = f"output_{sid}"
            for expected, events in [
                ("unknown", [(10000, OFF), (10100, {key: "?"}), (10200, {key: "0"})]),
                (
                    "reactivated",
                    [(10000, OFF), (10100, {key: "1"}), (10101, {key: "0"})],
                ),
                ("still_high", [(10000, OFF | {key: "1"})]),
                ("order_uncertain", [(2, {key: "0"}), (10000, OFF)]),
            ]:
                r = edges.review(*fixture(events))
                self.assertEqual(r["axes"][sid]["state"], expected)
                self.assertIsNone(r["joint"])
                self.assertFalse(r["all_fell_and_low_3s"])

    def test_last_axis_bound(self):
        for dt in (-1, 0, 1):
            r = edges.review(
                *fixture([(50, OFF | {"output_34": "1"}), (10000 + dt, OFF)])
            )
            self.assertEqual(r["joint"]["low_tail_min_us"], 3000000 - dt)
            self.assertEqual(r["all_fell_and_low_3s"], dt <= 0)

    def test_reject_incomplete_or_mixed(self):
        raw, meta = fixture()
        for key, value in [
            ("kind", "software"),
            ("clock", "mcu_us"),
            ("lost_edges", 1),
            ("rows", 4),
            ("complete", 1),
            ("relative_error_bound_us", False),
            ("end_us", 3010101),
            ("trigger_evidence", ""),
            ("channel_map", ""),
            ("calibration", None),
        ]:
            self.assertIn("invalid", edges.review(raw, meta | {key: value}))
        self.assertIn("invalid", edges.review(fixture([(10000, OFF)])[0], meta))
        for events in [
            [(100, OFF), (99, OFF)],
            [(10, {"trigger": "0"})],
            [(10, {"tx": "x"})],
        ]:
            self.assertIn("invalid", edges.review(*fixture(events)))


PRIOR = [(-80, {"progress": "1", "tx": "0"}), (-50, {"tx": "1"})]


def supply_trace(board, changes, prior=PRIOR):
    raw, meta = fixture(prior + changes, board=board)
    return raw, meta | {
        "board": board,
        "board_evidence": "model",
        "supply_calibration": "model",
        "fault_evidence": "model",
    }


class Supplies(unittest.TestCase):
    def test_separate_rails_and_outputs(self):
        for board, channels in edges.SUPPLIES.items():
            down = dict.fromkeys(channels, "0")
            raw, meta = supply_trace(board, [(9000, down), (10000, OFF)])
            report = edges.review(raw, meta, supply=True)
            self.assertTrue(report["silent_cut_pattern"])
            self.assertEqual(
                report["supply_joint"]["last_fall_bounds_us"], [8998, 9002]
            )
            self.assertEqual(report["joint"]["low_tail_min_us"], 3000000)
            self.assertFalse(
                report["hardware_clearance"]
                or report["independent_stop_verified"]
                or report["physical_release_verified"]
            )
            self.assertIn("invalid", edges.review(raw, meta))
            for field, value in [
                ("board", "unknown"),
                ("board_evidence", ""),
                ("supply_calibration", None),
                ("fault_evidence", False),
                ("rx_mode", "reply_only"),
            ]:
                self.assertIn(
                    "invalid", edges.review(raw, meta | {field: value}, supply=True)
                )
            for key in [*channels, *OFF]:
                for events in [
                    [(10000, (down | OFF) | {key: "1"})],
                    [(10000, down | OFF), (10001, {key: "1"}), (10002, {key: "0"})],
                    [(10000, down | OFF), (10001, {key: "?"})],
                    [(2, {key: "0"}), (10000, down | OFF)],
                    [(10000, (down | OFF) | {key: "1"}), (10001, {key: "0"})],
                ]:
                    with self.subTest(key=key, board=board, events=events):
                        r = edges.review(*supply_trace(board, events), supply=True)
                        self.assertFalse(r["silent_cut_pattern"])
                        self.assertEqual(
                            r["blockers"],
                            [
                                "supply_fall_or_dwell"
                                if key in channels
                                else "output_fall_or_dwell"
                            ],
                        )

    def test_silence_and_support(self):
        board = "V1.1"
        off = [(10000, OFF | dict.fromkeys(edges.SUPPLIES[board], "0"))]
        for prior, changes, reason in [
            ([], [], "progress_no_prior_edge"),
            (PRIOR[:1], [], "tx_not_idle_high"),
            (PRIOR, [(1, {"tx": "0"})], "tx_not_quiet"),
            (PRIOR, [(20, {"progress": "?"})], "progress_not_quiet"),
            (PRIOR, [(20, {"support": "0"}), (21, {"support": "1"})], "support"),
            (PRIOR + [(-2, {"progress": "0"})], [], "progress_not_quiet"),
        ]:
            r = edges.review(*supply_trace(board, changes + off, prior), supply=True)
            self.assertIn(reason, r["blockers"])
            self.assertFalse(r["silent_cut_pattern"])
        self.assertIn("invalid", edges.review(*fixture(), supply=True))
