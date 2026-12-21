"""Synthetic reference points for release-relative encoder counts."""

import unittest

from m2_release_motion import MASK, measure


def trace(model=False):
    rows = []
    for i in range(292):
        phase = 265
        if model and i >= 2:
            phase = 261 if i == 2 else 256
        delta = {0: 0, 1: 1, 2: 9, 3: 9, 71: 4, 291: 5}.get(i, 3)
        rows.append(
            {
                "seq": (MASK + i) & MASK,
                "sample_us": (MASK - 20000 + 10000 * i) & MASK,
                "posture_status": phase,
                "enabled": i == 0,
                "angles": [0] * 9 + [-delta * 360 / 4095] + [0] * 5,
            }
        )
    return rows


class ReleaseMotion(unittest.TestCase):
    def test_peak_before_settled(self):
        for model in (False, True):
            result = measure(trace(model), model=model)
            self.assertFalse(result["hardware_clearance"])
            self.assertEqual(result["off_seq"], 0)
            self.assertEqual(
                result["axes"][24],
                {
                    "first_ticks": 1,
                    "peak_ticks": 9,
                    "peak_us": 10000,
                    "off_span": 8,
                    "late_span": 2,
                    "final_ticks": 5,
                },
            )
            self.assertEqual(result["axes"][23]["off_span"], 0)

    def test_incomplete_or_incompatible(self):
        for field, value in [
            ("seq", 1),
            ("sample_us", 0),
            ("enabled", True),
            ("posture_status", 261),
            ("angles", [0] * 14),
        ]:
            rows = trace()
            rows[15][field] = value
            with self.subTest(field=field), self.assertRaises(ValueError):
                measure(rows, model=False)
        with self.assertRaises(ValueError):
            measure(trace()[:-1], model=False)
        with self.assertRaises(ValueError):
            measure(trace(), model=True)
