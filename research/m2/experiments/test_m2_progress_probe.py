import unittest

from m2_progress_probe import Progress, SourceProgress


class Probes(unittest.TestCase):
    def test_delayed_completion_does_not_refresh_from_receive(self):
        for origin in (0, 2**32 - 1, 2**63):
            for delay in (0, 1, 30, 74, 75, 76):
                p = Progress(11, origin, 75)
                key = p.issue(origin)
                self.assertEqual(p.complete(origin + delay, *key, True), delay < 75)
                self.assertEqual(p.due, origin + 75)
                self.assertFalse(p.check(origin + 75))
                self.assertEqual(p.fault, "expired")

    def test_replacement_at_old_deadline(self):
        for dt in (74, 75, 76):
            p = Progress(1, 0, 75)
            self.assertTrue(p.complete(10, *p.issue(1), True))
            key = p.issue(70)
            self.assertEqual(p.complete(dt + 1, *key, True), dt == 74)
            self.assertEqual(p.due, 145 if dt == 74 else 76)

    def test_bad_or_duplicate_response_latches(self):
        for packet in [
            (2, 1, True),
            (1, 0, True),
            (1, 2, True),
            (1, 1, False),
            (1, 1, 1),
            (True, 1, True),
        ]:
            p = Progress(1, 0, 75)
            key = p.issue(1)
            self.assertFalse(p.complete(2, *packet))
            self.assertFalse(p.complete(3, *key, True))
            self.assertIsNone(p.issue(4))
        p = Progress(1, 0, 75)
        self.assertTrue(p.complete(2, *p.issue(1), True))
        self.assertFalse(p.complete(3, 1, 1, True))

    def test_silence_on_both_sides(self):
        p = Progress(1, 0, 75)
        key = p.issue(1)
        self.assertFalse(p.complete(101, *key, True))
        self.assertEqual(p.detected, 101)
        self.assertFalse(p.report()["independent_stop_verified"])
        self.assertFalse(p.report()["physical_release_verified"])
        self.assertFalse(p.report()["hardware_clearance"])

    def test_overlap_and_rollback(self):
        p = Progress(1, 0, 75)
        p.issue(1)
        self.assertIsNone(p.issue(2))
        self.assertEqual(p.fault, "overlap")
        p = Progress(1, 5, 75)
        self.assertFalse(p.check(4))
        self.assertEqual(p.fault, "clock")


class SourceBounds(unittest.TestCase):
    def test_old_sample_never_extends(self):
        for offset in (0, 2**32, 2**63):
            p = SourceProgress(1, 100, 75)
            self.assertTrue(
                p.complete(
                    115, *p.issue(100), True, source_ns=offset, checked_ns=offset + 20
                )
            )
            self.assertEqual(p.due, 155)
            self.assertTrue(
                p.complete(
                    140, *p.issue(139), True, source_ns=offset, checked_ns=offset + 45
                )
            )
            self.assertEqual(p.due, 155)
            self.assertFalse(
                p.complete(
                    155,
                    *p.issue(150),
                    True,
                    source_ns=offset + 59,
                    checked_ns=offset + 60,
                )
            )
            self.assertEqual(p.fault, "expired")

    def test_fresh_source_or_exhausted_at_receipt(self):
        for age in (0, 65, 66, 75, 80):
            p = SourceProgress(1, 0, 75)
            self.assertTrue(p.complete(3, *p.issue(0), True, source_ns=0, checked_ns=2))
            self.assertEqual(
                p.complete(29, *p.issue(20), True, source_ns=20, checked_ns=20 + age),
                age < 66,
            )
            self.assertEqual(p.due, 95 - age)
            self.assertFalse(p.report()["hardware_clearance"])

    def test_missing_and_regressing_worker_time(self):
        for a, b in [
            (None, None),
            (False, 2),
            (1, True),
            (-1, 2),
            (2, 1),
            (0, 4),
            (1, 1),
        ]:
            p = SourceProgress(1, 0, 75)
            self.assertTrue(p.complete(1, *p.issue(0), True, source_ns=1, checked_ns=2))
            self.assertFalse(
                p.complete(3, *p.issue(2), True, source_ns=a, checked_ns=b)
            )
            self.assertEqual(p.fault, "source_clock")
            self.assertEqual(p.due, 74)
            self.assertIsNone(p.issue(4))

    def test_stall_near_source_deadline(self):
        for delay in (0, 1, 100_000):
            p = SourceProgress(1, 71_548, 75_000)
            self.assertTrue(
                p.complete(
                    71_548, *p.issue(71_548), True, source_ns=0, checked_ns=71_548
                )
            )
            self.assertTrue(p.check(74_999))
            self.assertFalse(p.check(75_000 + delay))
            self.assertEqual(p.due, 75_000)
            self.assertEqual(p.detected, 75_000 + delay)
            self.assertFalse(p.report()["independent_stop_verified"])

    def test_relative_rate_bound_rounds_down(self):
        for invalid in (-1, True, 1.2, 1_000_000):
            with self.assertRaises(ValueError):
                SourceProgress(1, 0, 100, slow_ppm=invalid)
        for bound in (1, 1000, 500_000):
            for age in (1, 10, 65, 999):
                start = 2**63
                p = SourceProgress(1, start, 1001, slow_ppm=bound)
                self.assertEqual(p.due - start, 1001 * (1_000_000 - bound) // 1_000_000)
                key = p.issue(start + 1)
                self.assertTrue(
                    p.complete(start + 1, *key, True, source_ns=0, checked_ns=age)
                )
                expected = (1001 - age) * (1_000_000 - bound) // 1_000_000
                self.assertEqual(p.due, start + 1 + expected)
                self.assertFalse(p.check(p.due))

    def test_skew_and_transit_have_distinct_effects(self):
        from m2_source_clock import replay

        rows = [(1, 171548, 171548, 1, 100000)]
        gate = {"mode": 0, "trip": 0}

        def check(bound, out=0, back=0):
            return replay(rows, gate, -1000, bound, out, back)

        self.assertEqual(check(0)["late"], 1)
        self.assertEqual(check(1000)["late"], 0)
        self.assertEqual(check(1000, 0, 3451)["stop"], "end")
        for out in (0, 2000, 3452):
            result = check(1000, out, 3452 - out)
            self.assertEqual(result["stop"], "reply")
            self.assertEqual(result["slack_us"], out)
        rows.append((2, 172548, 172548, 0, 0))
        self.assertEqual(check(1000, 0, 2000)["stop"], "overlap")
