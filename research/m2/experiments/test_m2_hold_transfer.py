import unittest

import m2_hold_transfer as transfer
import numpy as np


def block(n):
    rows = [
        {
            "seq": i + 1,
            "held_us": i * 10000,
            "imu_us": (i * 10000 - 50000) % 2**32,
            "fresh": True,
            "geometry": True,
        }
        for i in range(n)
    ]
    return rows, np.zeros((n, 3)), np.zeros((n, 3))


class Transfer(unittest.TestCase):
    def test_isolation(self):
        keys = ["diag01-1", "diag02-1", "yaw01-1", "yaw02-1", "yaw02-2", "yaw02-3"]
        expected = {(a, b) for a in keys[:3] for b in keys[3:]}
        self.assertEqual(
            set(transfer.pairs(keys)), expected | {(b, a) for a, b in expected}
        )

    def test_signed_sum_and_shift(self):
        t, d = block(1100), block(1100)
        d[2][400, 2] = 2.3
        t[1][400, 2] = -0.4
        for shift in (0, 1, -1):
            res = {x["mode"]: x for x in transfer.stress(t, d, shift)}
            self.assertEqual(res["full"]["lost"], 401 - shift if shift else None)
            self.assertEqual(res["no_z"]["state"], "reached")
            self.assertEqual(res["full"]["max_delta_us"], abs(shift) * 10000)
            self.assertFalse(res["full"]["hardware_clearance"])

    def test_shorter_record_is_not_extended(self):
        for a, b in ((990, 1200), (1200, 990)):
            for row in transfer.stress(block(a), block(b), 0):
                self.assertEqual(row["state"], "truncated")
                self.assertEqual(row["count"], 990)
        with self.assertRaises(ValueError):
            list(transfer.stress(block(20), block(20), 2))
