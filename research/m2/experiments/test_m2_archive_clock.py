import random
import unittest
from pathlib import Path

from m2_archive_clock import Bounds, audit


class Clock(unittest.TestCase):
    def test_changing_rate(self):
        # A fixed offset and a fixed slope both fail. At 1500 ppm the
        # clock is feasible with no slack at one of the samples.
        b = Bounds(
            [
                (1, 0, 1000, 1000),
                (2, 1000, 1002500, 1002500),
                (3, 2000, 2001000, 2001000),
            ],
            0,
        )
        self.assertEqual(b.minimum(), 1500)
        self.assertTrue(b.violation(1499, True))
        self.assertTrue(b.violation(1499, False))
        self.assertTrue(b.check_order([], 1500))
        self.assertFalse(b.check_order([], 1499))
        self.assertFalse(b.check_order([(1000, 1002501)], 1500))
        with self.assertRaises(ValueError):
            b.project(1002500, 1499)

    def test_clock_rounding_and_offset(self):
        for origin in (100000, 4 * 10**15):
            b = Bounds([(1, 0, origin, origin), (2, 1000, 0, origin + 1001000)], 0)
            self.assertEqual(b.minimum(), 0)
            self.assertEqual(b.project(origin + 100005, 0), (100, 101))
            self.assertEqual(b.project(origin + 100000, 0), (100, 100))
            self.assertEqual(b.project(origin + 100000, 1000), (99, 101))
            self.assertFalse(b.check_order([(100, origin + 100101)], 1000))
            self.assertTrue(b.check_order([(100, origin + 100100)], 1000))

    def test_quadratic_reference(self):
        rng = random.Random(308)
        for _ in range(100):
            true = 200000
            points = []
            for i in range(15):
                true += 1000000 + rng.randint(-2500, 2500)
                points.append(
                    (
                        i,
                        1000 * i,
                        true - rng.randrange(2000) if i % 3 else 0,
                        true + rng.randrange(2000),
                    )
                )
            b = Bounds(points, 0)
            required = 0
            for i, (_, start, tx, rx) in enumerate(points):
                for _, end, lo, hi in points[i + 1 :]:
                    dt = end - start
                    excess = max(lo - rx - 1000 * dt, 1000 * dt - hi + tx)
                    required = max(required, -((-excess * 1000) // dt))
            self.assertEqual(b.minimum(), required)
            self.assertTrue(b.check_order([], required))
            if required:
                self.assertFalse(b.check_order([], required - 1))

    def test_invalid(self):
        for last in [
            (2, 0, 1001, 1001),
            (1, 1, 2000, 2000),
            (2, 1, 3000, 2900),
            (2, 1, 0, 999),
            (2, True, 0, 1200),
        ]:
            with self.assertRaises(ValueError):
                Bounds([(1, 0, 1000, 1000), last])
        with self.assertRaises(ValueError):
            Bounds([(1, 0, 1000, 1000), (2, 1, 5000, 5000)], 0).minimum()

    def test_archives(self):
        base = Path(__file__).resolve().parents[1] / "runs"
        for name, suffix, minimum in [("rt01", "rt", 1335), ("rt02", "rt02", 1209)]:
            path = base / f"m2-controller-20261219-p0-{suffix}" / "probe01"
            if not path.exists():
                self.skipTest("pinned archives required")
            data = audit(path, name)
            self.assertTrue(data["fixed_rate_excluded"])
            self.assertEqual(data["minimum_symmetric_ppm"], minimum)
            self.assertFalse(data["hardware_clearance"])
            if name == "rt02":
                first, second = data["clock_only_scenarios"]
                low, high = data["gap_sample_relative_us"]
                self.assertTrue(first["feasible"] and second["feasible"])
                self.assertLess(first["dispatch_begin_us"], low)
                self.assertGreater(second["prior_decoded_us"], high)
