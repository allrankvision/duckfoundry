"""Check passive reconstruction only, never call a board or controller."""

import json
import unittest

import numpy as np
from m2_release_pose import IDS, ORDER, POLICY_IDS, UNIT, prefix, simulate
from m2_settling import INDEX, ROOT, read


class ReleasePose(unittest.TestCase):
    def rows(self):
        return [
            {
                "seq": i,
                "sample_us": i * 10000,
                "imu_us": i * 10000,
                "enabled": True,
                "angles": [j * UNIT for j in range(15)],
                "gyro_corrected": [0, 0, 0],
                "fused_gravity": [0, 0, -1],
            }
            for i in range(5)
        ]

    def test_order(self):
        start, raw = prefix(self.rows())
        self.assertEqual([IDS[i] for i in ORDER], list(POLICY_IDS))
        np.testing.assert_allclose(start.q[-1], np.array(ORDER) * UNIT)
        np.testing.assert_array_equal(raw[-1], 2047 - np.arange(15))

    def test_invalid_prefix(self):
        for key, value in (
            ("seq", 9),
            ("sample_us", 65000),
            ("enabled", False),
            ("angles", [0] * 14),
            ("gyro_corrected", [0, 0, np.nan]),
            ("fused_gravity", [0, 0, 0]),
        ):
            rows = self.rows()
            rows[-1][key] = value
            with self.subTest(key=key), self.assertRaises(ValueError):
                prefix(rows)
        rows = self.rows()
        rows[-1].update(imu_us=30000, gyro_corrected=[1, 0, 0])
        with self.assertRaisesRegex(ValueError, "repeated gyro"):
            prefix(rows)
        with self.assertRaises(ValueError):
            prefix(self.rows() + self.rows()[:1])

    @unittest.skipUnless((ROOT / "evidence.sha256").exists(), "requires pinned archive")
    def test_reconstruct_and_level(self):
        (digest,) = [
            line.split()[0]
            for line in read(ROOT / "evidence.sha256", INDEX).decode().splitlines()
            if line.endswith("/diag02/trace.json")
        ]
        rows = json.loads(read(ROOT / "diag02/trace.json", digest))["rows"]
        data = [r for r in rows if 6627 <= r["seq"] < 6632]
        args = data, (0.655, 0.185)
        actual = simulate(*args)
        level = simulate(*args, level=True)
        self.assertLess(actual["left_minus_right_mm"], -0.4)
        self.assertLess(abs(level["left_minus_right_mm"]), 1e-5)
        for result in (actual, level):
            self.assertFalse(result["hardware_clearance"])
            self.assertEqual(result["ticks"].shape, (301, 14))
            self.assertFalse(result["ticks"][0].any())
        j = POLICY_IDS.index(24)
        self.assertLess(actual["ticks"][10, j], -10)
        self.assertEqual(level["ticks"][10, j], 0)

        sole = simulate(*args, sole_gap="equal")
        restored = simulate(*args, level=True, sole_gap="original")
        gap = actual["left_minus_right_mm"]
        self.assertAlmostEqual(sole["left_minus_right_mm"], 0, places=5)
        self.assertAlmostEqual(sole["left_shift_mm"], -gap / 2)
        self.assertEqual(sole["roll_deg"], 0)
        self.assertEqual(restored["roll_deg"], level["roll_deg"])
        self.assertAlmostEqual(restored["left_minus_right_mm"], gap, places=5)
        for item in (sole, restored):
            self.assertEqual(item["original_gap_mm"], gap)
            self.assertFalse(item["hardware_clearance"])
            self.assertFalse(item["ticks"][0].any())
        with self.assertRaisesRegex(ValueError, "sole gap mode"):
            simulate(*args, sole_gap="unknown")
        for item in (level, sole):
            left, right = item["first_contact_ms"]
            self.assertEqual(left, right)
            self.assertIsNotNone(left)
            self.assertEqual(item["ticks"][10, j], 0)
        for item in (actual, restored):
            left, right = item["first_contact_ms"]
            self.assertLess(left, right)
            self.assertLess(item["ticks"][10, j], 0)
        same = simulate(*args, sole_gap="original")
        np.testing.assert_array_equal(same["ticks"], actual["ticks"])
