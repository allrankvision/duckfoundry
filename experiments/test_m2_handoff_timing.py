"""Deterministic simulation-clock checks. Does not contact hardware."""

import unittest

from m2_handoff_timing import ProposalClock


class HandoffTests(unittest.TestCase):
    def test_distinct_legs_and_first_unusable_microsecond(self):
        clock = ProposalClock(100_000, 10_000, 120_000, 4_000, 12_000)
        for now, stage in (
            (119_999, "upstream"),
            (120_000, "processing"),
            (124_000, "downstream"),
            (135_999, "downstream"),
            (136_000, "delivered"),
            (164_999, "delivered"),
            (165_000, "expired"),
        ):
            self.assertEqual(clock.stage(now), stage)

    def test_do_not_credit_local_samples_to_the_host(self):
        clock = ProposalClock(0, 0, 20_000, 0, 0)
        report = clock.audit(20_000, [30_000, 40_000])
        self.assertEqual(report["unseen_at_host_completion"], 2)
        self.assertEqual(report["remaining_us"], 55_000)
        self.assertFalse(report["hardware_clearance"])
        clock = ProposalClock(0, 0, 20_000, 10_000, 10_000)
        self.assertEqual(
            clock.audit(40_000, [30_000, 40_000])["unseen_at_host_completion"], 1
        )

    def test_expiry_overrides_delivery_even_at_exact_boundary(self):
        self.assertEqual(
            ProposalClock(0, 0, 20_000, 54_999, 0).stage(74_999), "delivered"
        )
        for compute, downstream in ((55_000, 0), (54_999, 1), (0, 55_000)):
            clock = ProposalClock(0, 0, 20_000, compute, downstream)
            self.assertEqual(clock.stage(75_000), "expired")
            self.assertEqual(clock.stage(80_000), "expired")

    def test_reject_invalid_or_ambiguous_clocks(self):
        for args in (
            (1, 0, 0, 0, 0),
            (0, -1, 0, 0, 0),
            (0, 0, 0, True, 1),
            (0, 0, 0, 1, 1.5),
        ):
            with self.assertRaises(ValueError):
                ProposalClock(*args)
        clock = ProposalClock(5, 0, 8, 0, 0)
        for now in (4, False, float("nan")):
            with self.assertRaises(ValueError):
                clock.stage(now)
        for data in ([8], [10, 10], [11, 10], [False], [9.1]):
            with self.assertRaises(ValueError):
                clock.audit(20, data)
