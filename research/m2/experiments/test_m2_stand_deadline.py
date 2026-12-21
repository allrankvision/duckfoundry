import unittest

import m2_stand_deadline as d


class Deadline(unittest.TestCase):
    def test_strict_deadline(self):
        self.assertFalse(d.impossible(2499999, False, 0, False))
        self.assertTrue(d.impossible(2500000, False, 100000, False))
        self.assertTrue(d.impossible(3000000, True, 500000, False))
        self.assertFalse(d.impossible(3000000, True, 500001, False))
        self.assertFalse(d.impossible(12500000, True, 10000000, True))

    @unittest.skipUnless(d.ROOT.exists(), "requires historical onboard logs")
    def test_replay(self):
        rows = d.run()
        self.assertEqual(
            [r.get("lost", {}).get("seq") for r in rows],
            [5023, 4583, 4660, None, None, 12546],
        )
        for r in rows:
            self.assertLessEqual(set(r.get("diff_phase", {})), {4})
            self.assertLessEqual(r["peak"], 6)
            seq, t, rejected, dwell = r["fade"]
            self.assertLess(seq, r["down"])
            self.assertLess(r["down"], r["off"])
            self.assertLess(r["off"], r["end"][0])
            if "lost" in r:
                loss = r["lost"]
                self.assertGreater(loss["speed"], 2)
                self.assertTrue(
                    loss["flat"]
                    and loss["height_mm"] >= 0.9 * 139.158
                    and loss["head_deg"] <= 12
                )
                self.assertLess(loss["seq"], seq)
                self.assertTrue(rejected and t >= 12500000)
                self.assertEqual(r["end"][1:], [25, 264])
            else:
                self.assertTrue(not rejected and t < 12500000 and dwell >= 10000000)
                self.assertEqual(r["end"][1:], [0, 263])
