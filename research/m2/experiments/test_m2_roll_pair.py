import unittest

import m2_roll_pair as p
import m2_roll_windows as w
import numpy as np


class PairTest(unittest.TestCase):
    def test_angle(self):
        eye = np.eye(3)
        for x in (0.0, 1.0e-8, 0.5, 90.0, 180.0):
            c, s = np.cos(np.radians(x)), np.sin(np.radians(x))
            rot = np.array([[c, -s, 0], [s, c, 0], [0, 0, 1]])
            self.assertAlmostEqual(p.separation(eye, rot), x, places=11)
            self.assertAlmostEqual(p.separation(rot, eye), x, places=11)

    def test_command(self):
        a = np.zeros((len(p.MS), 49))
        a[:, 5:8] = [0.5, 0.5, 1.0]
        a[:, 8:35] = np.tile(np.eye(3).flatten(), 3)
        b = a.copy()
        for j in p.AXES:
            a[(p.MS >= 0) & (p.MS < 10), 35 + p.POLICY_IDS.index(p.MOTORS[j])] = (
                2 * np.radians(p.UNIT)
            )
        self.assertEqual(p.pair(a, b, 0)[1]["head_deg"], 0.0)
        for col, value in ((3, 0.01), (32, 0.001), (35, 1e-10), (5, np.nan)):
            bad = b.copy()
            bad[0, col] += value
            with self.assertRaises(ValueError):
                p.pair(a, bad, 0)
        with self.assertRaises(ValueError):
            p.pair(a, b, 10)

    def test_support(self):
        a = np.zeros((4, 8))
        a[:, 5:8] = [[0.45, 0.45, 1], [0.3, 0.599, 1], [0.8, 0.3, 0], [0.42, 0.61, 1]]
        self.assertEqual(p.support(a)["unsupported_ms"], 4)

    def test_boundary(self):
        a = [
            {
                "sample_us": i * 10000,
                "imu_us": i * 10000,
                "seq": i,
                "gyro_corrected": [0, 0, float(i)],
            }
            for i in range(30)
        ]
        before, after = w.observation(a, 14)
        self.assertEqual((before["seq"], after["seq"]), (14, 24))
        a[15]["imu_us"] = 140000
        with self.assertRaises(ValueError):
            w.observation(a, 14)


@unittest.skipUnless((p.ROOT / "evidence.sha256").exists(), "needs local archives")
class Archive(unittest.TestCase):
    def test_pair(self):
        r = p.job((0, "archive"))
        q = r["device"][1]
        self.assertAlmostEqual(q["measured_peak"], 1.23670894)
        self.assertGreater(q["rms_error"], q["rms_change"])
        self.assertEqual(q["measured_span_ticks"], [0, 0])
        for result in r["paired"]:
            for name in ("original", "removed"):
                self.assertEqual(result[name]["unsupported_ms"], 0)

    def test_early(self):
        a = p.job((-6, "imp100"))
        self.assertEqual(a["onset_ms_from_decision"], 4)
        self.assertGreater(a["paired"][0]["peak_roll_ticks"], 0.0)
        self.assertEqual(a["device"][0]["max_change"], 0.0)

    def test_exact_frame(self):
        rows, _, _, i = p.inputs()
        alt = p.variant(rows, i)
        self.assertNotEqual(alt[i]["targets"], rows[i]["targets"])
        rows[i]["targets"][2] += p.UNIT
        with self.assertRaises(ValueError):
            p.variant(rows, i)
        with self.assertRaises(ValueError):
            p.variant(rows, i + 1)

    def test_matched_controls(self):
        data = w.cases()
        case = data["yaw02"]
        self.assertEqual(case["after"]["us"], 4687)
        self.assertEqual(len(case["controls"]), 106)
        self.assertEqual(
            sum(v["after"]["dps"] >= case["after"]["dps"] for v in case["controls"]), 8
        )
        self.assertEqual(
            max(case["controls"], key=lambda v: v["after"]["dps"])["after"]["seq"], 8453
        )
        other = data["charge09"]
        self.assertEqual(other["before"]["us"], -6137)
        self.assertGreater(other["before"]["dps"], 2.0)
        self.assertLess(other["after"]["dps"], 2.0)
