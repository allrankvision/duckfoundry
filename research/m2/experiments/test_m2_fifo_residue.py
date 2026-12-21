"""Release framing tests on isolated, in-memory FIFO byte streams."""

import unittest

import m2_fifo_residue as replay
from m2_off_wire import review
from m2_stop_join import review as join
from test_m2_off_wire import add, packet, sample
from test_m2_stop_join import inputs, signals


class ReleasePrefix(unittest.TestCase):
    def test_ambiguous_broadcast_even_with_consistent_edges(self):
        off = packet(254, 4, 3, 40, 0)
        for initial in (True, False):
            r = sample()
            if not initial:
                add(r, "tx", off)
            add(r, "tx", b"\xff" + off)
            self.assertEqual(review(r)["invalid"], "ambiguous_off_prefix")
            report = join(*inputs(r, signals(r)))
            self.assertEqual(report["invalid"], "invalid_uart")
            self.assertFalse(report["tx_timing_compatible"])

    def test_prefixed_query_remains_valid(self):
        r = sample()
        add(r, "tx", packet(254, 4, 3, 40, 0))
        add(r, "tx", b"\xff" + packet(10, 4, 2, 40, 1))
        add(r, "rx", packet(10, 3, 0, 0))
        self.assertEqual(review(r)["axes"][10]["observation"], "single_zero")

    @unittest.skipUnless(
        (replay.tx.CORE / "zephyrSerial.cpp").exists()
        and (replay.tx.YAW / "scs_bus.h").exists(),
        "local yaw01 and Zephyr archive",
    )
    def test_all_byte_cuts(self):
        rows = replay.run()
        result = replay.audit(rows)
        self.assertEqual(result["discard_incomplete_prefix"], 112)
        self.assertEqual(result["resume_full_goal_before_off"], 114)
        self.assertEqual(result["isolated_off_not_forwarded"], 114)
        for (cut, path), (_, _, stream) in rows.items():
            with self.subTest(cut=cut, path=path):
                r = sample()
                add(r, "tx", stream)
                report = review(r)
                self.assertEqual("invalid" not in report, (cut, path) == (0, 1))
                self.assertFalse(report["hardware_clearance"])
