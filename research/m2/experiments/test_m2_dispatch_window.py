import unittest

import m2_dispatch_window as w


class Opportunity(unittest.TestCase):
    def test_edges(self):
        self.assertEqual(w.first_free(0, 10, 2, [(3, 5)]), 0)
        self.assertEqual(w.first_free(0, 10, 3, [(3, 5)]), 6)
        self.assertIsNone(w.first_free(0, 9, 3, [(3, 5), (9, 10)]))
        self.assertIsNone(w.first_free(5, 4, 0, []))
        self.assertEqual(w.ceiling(lambda x: x <= 715115), 715115)
        self.assertIsNone(w.ceiling(lambda x: False))

    @unittest.skipUnless(
        all(
            (w.ROOT / ("m2-controller-202612" + n) / "probe01/info.json").exists()
            for n in list(w.PINS)[:2]
        ),
        "needs unloaded traces",
    )
    def test_archived(self):
        data = w.run()
        g = data["500000/1000000"]
        self.assertEqual(
            [g[str(t)]["frame"] for t in (3590, 105572, 3539, 24321, 24323)],
            [3584, 105566, 3532, None, None],
        )
        self.assertEqual(g["24321"]["slot_gap"], 1)
        self.assertLess(g["24323"]["room_ns"], 0)
        self.assertIsNone(g["joint"])
        self.assertEqual(g["split"]["frame"], 24316)
        self.assertGreater(g["split"]["spare_ns"], 1000000)
        self.assertIsNone(data["2000000/0"]["split"])
        self.assertEqual(data["ceilings_ns"]["500000"]["joint"], 715115)
        self.assertEqual(data["ceilings_ns"]["500000"]["split"], 2092156)

    @unittest.skipUnless(
        (w.ROOT / "m2-controller-20261219-p0-watch/probe01/info.json").exists(),
        "needs watch",
    )
    def test_bracket(self):
        tl = w.Timeline("19-p0-watch")
        for split, cap in ((False, 715115), (True, 2092156)):
            self.assertIsNotNone(tl.joint(cap, 500000, split))
            self.assertIsNone(tl.joint(cap + 1, 500000, split))
