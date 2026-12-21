import unittest

import m2_dispatch_bound as d
from m2_historical_lineage import ROOT


class Bound(unittest.TestCase):
    def test_age_interval(self):
        self.assertEqual(d.bounds(14, 12, 0xFFFFFFF6), (24, 36))
        self.assertEqual(d.bounds(75000, 1, 1), (74999, 75000))
        self.assertRaises(ValueError, d.bounds, 1, 10, 2)
        self.assertRaises(ValueError, d.bounds, 10, 0, 1)

    @unittest.skipUnless(
        all(
            (ROOT / ("m2-controller-202612" + n) / "probe01/info.json").exists()
            for n in d.PINS
        ),
        "needs M2T1 tapes",
    )
    def test_archives(self):
        results = [d.run(n) for n in d.PINS]
        self.assertEqual([x["changed"] for x in results], [20756, 19672, 0, 0])
        self.assertEqual([len(x["unadvanced_direct"]) for x in results], [29, 24, 0, 0])
        self.assertEqual(
            [x["residual"] for x in results],
            [[3590, 105572], [3539, 24321, 24323], [], []],
        )
        self.assertTrue(all(not x["uncertain"] for x in results))
        late = [
            e
            for x in results
            for e in x["details"]
            if e["next_after_prior_lock_ns"] > 0
        ]
        self.assertEqual([e["latest_frame"] for e in late], [75605, 3535, 24315])
        self.assertEqual(
            [e["following_callback_minus_dispatch_ns"] for e in late],
            [4252047, -506866, 627404],
        )
        self.assertTrue(all(e["new_age_bounds_us"][1] < 75000 for e in late))
