import unittest

from m2_yaw_turns import YAW, evaluate, turns


def series(n=60):
    return [
        {
            "seq": i,
            "q": [0] * 15,
            "t": [0] * 15,
            "held": i * 10000,
            "sample": i * 10000 + 5000,
            "imu": i * 10000,
            "w": [0, 0, 0],
            "g": [0, 0, -1],
            "lost": False,
        }
        for i in range(n)
    ]


class Timing(unittest.TestCase):
    def test_plateau_boundary(self):
        rows = series()
        for r in rows[10:20]:
            r["q"][YAW] = 1
        for r in rows[31:]:
            r["q"][YAW] = 1
        self.assertEqual([e["seq"] for e in turns(rows)], [20])

    def test_projection_and_reads(self):
        rows = series()
        rows[25]["q"][YAW] = 1
        rows[24]["t"][2] = 1
        rows[25]["t"][3] = 1
        rows[25]["w"] = [-3, 0, 0]
        rows[25]["g"] = [-2, 0, 0]
        rows[26]["w"] = [0, 0, 3]
        rows[30]["w"] = [0, 0, 2]
        rows[-1]["w"] = [0, 0, 3]
        result = evaluate("trial", rows)
        (p,) = result["peaks"]
        self.assertEqual(p["targets"], [12])
        self.assertEqual(p["vertical"], -3)
        self.assertEqual(p["nearest"], [26, -1, -15000])
        self.assertTrue(result["steps"][0]["complete"])
        self.assertEqual(result["steps"][0]["lags"], [-15000])
        rows[26]["lost"] = True
        self.assertFalse(evaluate("trial", rows)["peaks"][-1]["covered"])

    def test_gap(self):
        rows = series()
        del rows[3]
        with self.assertRaises(ValueError):
            evaluate("trial", rows)
