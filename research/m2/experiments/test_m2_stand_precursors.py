import unittest

import m2_stand_precursors as p


class History(unittest.TestCase):
    def test_boundaries(self):
        for age in (19999, 20000, 20001):
            events = [[age, "angles", 14, -1]]
            self.assertEqual(p.screen(events, 20000), age >= 20000)
        self.assertFalse(
            p.screen([[50000, "targets", 14, 1], [50000, "angles", 23, 1]], 0)
        )

    def test_strictly_before_imu(self):
        r = [
            {
                "read": i * 10000,
                "imu": i * 10000 - 10000,
                "targets": [0] * 15,
                "angles": [i] * 15,
                "t": i * 10000,
                "speed": 0,
                "seq": i,
            }
            for i in range(14)
        ]
        w = p.window(r, 13, 100000)
        self.assertEqual(
            [e[0] for e in w["events"][::15]], list(range(100000, 0, -10000))
        )
        self.assertRaises(ValueError, p.window, r, 10, 100000)

    @unittest.skipUnless(p.ROOT.exists(), "needs local historical feedback")
    def test_cases_and_controls(self):
        data = p.run()
        self.assertEqual(
            [[p.axes(w) for w in group] for group in data["matched"]],
            [[[14], [], []], [[32], [], []], [[14], [], []], [[32], [14], [23]]],
        )
        trials = data["trials"]
        self.assertEqual([len(t["crossings"]) for t in trials], [4, 8, 1, 0, 0, 7])
        self.assertEqual(sum(v[0] for t in trials for v in t["stats"].values()), 5769)
        self.assertFalse(
            any(p.axes(w, "targets") for t in trials for w in t["crossings"])
        )
        for lag, expected in [(0, [780, 20]), (20000, [746, 20]), (50000, [653, 18])]:
            self.assertEqual(
                [sum(t["flags"][lag][j] for t in trials) for j in (0, 1)], expected
            )
