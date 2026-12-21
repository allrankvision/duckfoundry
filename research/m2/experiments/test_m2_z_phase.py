import unittest

from m2_z_phase import changes, match, window


def tick(i):
    return {
        "held": 2500000 + i * 10000,
        "sample": i * 10000 + 5,
        "imu": i * 10000,
        "still": True,
        "q": [0] * 15,
        "t": [0] * 15,
    }


class ZPhase(unittest.TestCase):
    def test_target_echo_and_joint_clocks(self):
        rows = [tick(i) for i in range(5)]
        rows[2]["q"][12] = 1
        rows[2]["t"][4] = 2
        steps = changes(rows)
        self.assertEqual(
            window(rows[2], steps, 10000),
            [[-9995, "target", 14, 2], [5, "feedback", 32, 1], [5, "target", 14, -2]],
        )
        self.assertEqual(window(rows[2], steps, 4), [])

    def test_match_no_reuse_or_short_windows(self):
        rows = [tick(i) for i in range(20)]
        rows[4]["still"] = False
        out = list(match(rows, [1, 6, 7, 18], [60000, 70000], 10000))
        self.assertEqual(
            out, [(1, None, False), (6, 3, True), (7, 9, True), (18, None, False)]
        )

    def test_no_quiet_control(self):
        rows = [tick(i) for i in range(10)]
        self.assertEqual(
            list(match(rows, [5], [r["imu"] for r in rows], 10000)), [(5, None, True)]
        )
