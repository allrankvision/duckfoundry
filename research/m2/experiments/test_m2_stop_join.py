"""Synthetic external UART and observer waveforms; never touch a device."""

import hashlib
import json
import unittest

from m2_stop_join import review
from test_m2_off_wire import IDS, YAW, add, packet, sample, traces
from test_m2_stop_edges import OFF, fixture


def signals(record, direction="tx"):
    events = {}
    level = 1
    for row in record["bytes"]:
        if row["direction"] != direction:
            continue
        for i, b in enumerate([0, *[(row["value"] >> j) & 1 for j in range(8)], 1]):
            if level != b:
                events[row["start_us"] + i] = {
                    ("tx" if direction == "tx" else "reply_rx"): str(b)
                }
            level = b
    return events


def inputs(record, events, *, rx=False):
    raw, meta = fixture(sorted(events.items()), end=3_080_002, rx=rx)
    meta["capture"] = record["capture"]
    uart = json.dumps(record).encode()
    settings = json.dumps(meta).encode()
    return (
        uart,
        raw,
        settings,
        {
            "capture": meta["capture"],
            "epoch": record["epoch"],
            "window_seq": record["window_seq"],
            "format": "1Mbps_8N1_MCU_TX_REPLY_RX" if rx else "1Mbps_8N1_MCU_TX",
            "trigger_observer_us": 100,
            "trigger_wire_us": 0,
            "sync_bound_us": 1,
            "anchor_evidence": "synthetic common pulse",
            "wire_sha256": hashlib.sha256(uart).hexdigest(),
            "metadata_sha256": hashlib.sha256(settings).hexdigest(),
            "edges_sha256": meta["sha256"],
        },
    )


class StopJoin(unittest.TestCase):
    def setUp(self):
        self.r = sample()
        add(self.r, "tx", packet(254, 4, 3, 40, 0))
        add(self.r, "tx", packet(10, 4, 2, 40, 1))
        add(self.r, "rx", packet(10, 3, 0, 0))
        self.events = signals(self.r)
        self.end = self.r["bytes"][-1]["stop_us"]

    def check(self, events):
        combined = signals(self.r, "rx")
        for t, changes in events.items():
            combined.setdefault(t, {}).update(changes)
        result = review(*inputs(self.r, combined, rx=True))
        for attr in (
            "physical_release_verified",
            "hardware_clearance",
            "independent_stop_verified",
        ):
            self.assertFalse(result[attr])
        return result

    def test_tx_alone_never_orders_replies(self):
        result = review(*inputs(self.r, self.events | {80000: OFF}))
        self.assertTrue(result["tx_timing_compatible"])
        self.assertFalse(result["reply_rx_checked"])
        self.assertEqual(result["axes"][10]["order"], "unknown")
        self.assertEqual(
            review(*inputs(self.r, self.events, rx=True))["invalid"], "rx_edge_count"
        )
        self.assertEqual(
            self.check(self.events | {600: {"reply_rx": "?"}})["invalid"], "rx_unknown"
        )

    def test_order_interval(self):
        for offset, state in (
            (-6, "before"),
            (-5, "uncertain"),
            (0, "uncertain"),
            (5, "uncertain"),
            (6, "after"),
        ):
            r = self.check(self.events | {self.end + offset: OFF})
            self.assertTrue(r["tx_timing_compatible"])
            self.assertEqual(r["axes"][10]["order"], state)
            self.assertEqual(r["axes"][11]["order"], "unknown")
            self.assertEqual(
                r["axes"][10]["fall_minus_reply_end_us"], [offset - 5, offset + 5]
            )

    def test_wrong_waveform(self):
        later = {t + 6: v for t, v in self.events.items()}
        self.assertEqual(self.check(later)["invalid"], "tx_outside_anchor")
        drift = {t + (-3 if t < 190 else 3): v for t, v in self.events.items()}
        self.assertEqual(self.check(drift)["invalid"], "tx_interval_drift")
        for change in (
            {300: {"tx": "?"}},
            {300: {"tx": "0"}, 301: {"tx": "1"}},
            {100: {"tx": "1"}},
        ):
            self.assertIn("invalid", self.check(self.events | change))
        self.assertIn("invalid", self.check({}))
        self.assertEqual(
            self.check(self.events | {100006: {"tx": "0"}, 100007: {"tx": "1"}})[
                "later_tx_edges"
            ],
            2,
        )
        self.r["bytes"][0]["stop_us"] -= 1
        self.assertEqual(self.check(self.events)["invalid"], "not_1Mbps_8N1")

    def test_provenance(self):
        *args, m = inputs(self.r, self.events)
        for key in (
            "capture",
            "window_seq",
            "epoch",
            "trigger_observer_us",
            "sync_bound_us",
            "wire_sha256",
            "edges_sha256",
            "metadata_sha256",
            "anchor_evidence",
            "format",
        ):
            with self.subTest(key=key):
                self.assertIn("invalid", review(*args, m | {key: False}))
        self.r["kind"] = "independent_uart"
        self.assertEqual(self.check(self.events)["invalid"], "mixed_sources")

    @unittest.skipUnless(YAW.is_dir(), "requires pinned yaw01")
    def test_crossed_responses(self):
        cases = dict(traces())
        self.assertEqual(len(cases), 16)
        accepted = [0, 0]
        for rx in (False, True):
            for i, record in cases.items():
                events = signals(record) | {80000: OFF}
                if rx:
                    events.update(signals(record, "rx"))
                _, raw, meta, m = inputs(record, events, rx=rx)
                for j, other in cases.items():
                    if i == j:
                        continue
                    # Recalculate file hashes deliberately. Require an independent
                    # mismatch in the waveform, not a trivial content hash error.
                    data = json.dumps(other).encode()
                    result = review(
                        data,
                        raw,
                        meta,
                        m | {"wire_sha256": hashlib.sha256(data).hexdigest()},
                    )
                    self.assertFalse(result["same_episode_verified"])
                    accepted[int(rx)] += int(result["tx_timing_compatible"])
        self.assertEqual(accepted, [112, 0])

    @unittest.skipUnless(YAW.is_dir(), "requires pinned yaw01")
    def test_yaw_profile(self):
        for index, r in traces():
            self.r = r
            events = signals(r)
            result = self.check(events | {80000: OFF})
            self.assertTrue(result["tx_timing_compatible"], result)
            orders = {a["order"] for a in result["axes"].values()}
            self.assertEqual(orders, {"after"} if index == 1 else {"unknown"})
            if index == 1:
                self.assertEqual(result["tx_edges"], 936)
                for sid in IDS:
                    key = f"output_{sid}"
                    high = self.check(events | {80000: OFF | {key: "1"}})
                    self.assertEqual(high["axes"][sid]["enable"], "still_high")
                    self.assertEqual(high["axes"][sid]["order"], "unknown")
                    self.assertFalse(high["all_fell_and_low_3s"])
