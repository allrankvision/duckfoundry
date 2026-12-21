import unittest

import m2_hold_gate as gate
import m2_stand_deadline as replay
import numpy as np


def trial(n, offset=0):
    return [
        {
            "seq": k + 1,
            "held_us": offset + k * 10000,
            "imu_us": (2**32 - 20000 + k * 10000) % 2**32,
            "fresh": True,
            "geometry": True,
        }
        for k in range(n)
    ]


class HoldGate(unittest.TestCase):
    def test_deadline_and_censoring(self):
        speed = np.zeros((1001, 3))
        speed[:, 0] = 2
        self.assertEqual(gate.gate(trial(1001, 2499999), speed)["hit"], 1001)
        self.assertEqual(gate.gate(trial(1001, 2500000), speed)["state"], "missed")
        self.assertEqual(gate.gate(trial(1000), speed[:-1])["state"], "truncated")
        speed[520, 1] = 0.1
        self.assertEqual(gate.gate(trial(1001), speed)["lost"], 521)

    def test_fresh_and_geometry(self):
        rows = trial(1001)
        speed = np.zeros((1001, 3))
        rows[-1]["imu_us"] = rows[-2]["imu_us"]
        rows[-1]["fresh"] = False
        self.assertIsNone(gate.gate(rows, speed)["hit"])
        rows[340]["geometry"] = False
        self.assertEqual(gate.gate(rows, speed)["lost"], 341)

    def test_repeated_sample_inside_window(self):
        rows = trial(1001)
        rows[520].update(fresh=False, imu_us=rows[519]["imu_us"])
        result = gate.gate(rows, np.zeros((1001, 3)))
        self.assertEqual(result["hit"], 1001)
        self.assertEqual(result["repeat_frames"], [521])
        self.assertIsNone(result["first_uninterrupted_hit"])
        self.assertFalse(result["uninterrupted_at_hit"])

    def test_bad_model_or_time(self):
        rows = trial(1001)
        with self.assertRaises(ValueError):
            gate.gate(rows, np.zeros((1000, 3)))
        with self.assertRaises(ValueError):
            gate.gate(rows, np.full((1001, 3), np.nan))
        rows[90]["seq"] += 1
        with self.assertRaises(ValueError):
            gate.gate(rows, np.zeros((1001, 3)))

    @unittest.skipUnless(replay.ROOT.exists(), "requires pinned historical holds")
    def test_all_missed_opportunities(self):
        actual = []
        for item in replay.run(hold_inputs=True):
            rows = item["hold"]
            result = gate.gate(rows)
            actual.append((result["lost"], result["hit"]))
            if result["lost"] is not None:
                at = result["lost"] - rows[0]["seq"]
                self.assertTrue(rows[at]["geometry"])
                self.assertFalse(rows[at]["slow"])
                # A zero angular velocity surrogate misses all four resets.
                self.assertEqual(
                    gate.gate(rows, np.zeros((len(rows), 3)))["state"], "reached"
                )
        self.assertEqual(
            actual,
            [
                (5023, None),
                (4583, None),
                (4660, None),
                (None, 5431),
                (None, 9454),
                (12546, None),
            ],
        )
