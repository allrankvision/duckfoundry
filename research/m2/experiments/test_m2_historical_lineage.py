import unittest

from m2_historical_lineage import PINS, ROOT, analyze, audit


class Historical(unittest.TestCase):
    def test_hidden(self):
        rx = [
            (i, i * 100, 0, cmd, 0, 100, *([0] * 10), i * 100, i * 100 + 1)
            for i, cmd in [(1, 1), (2, 2), (4, 4)]
        ]
        tx = [(i, 1, 100, 0, 0, 101 + i, 101 + i) for i in range(1, 5)]
        w = [0] * 18
        w[3:8] = [3, 3, 2, 4, 4]
        w[17] = 2
        rows = []
        self.assertEqual(analyze(rx, tx, w, rows.append)["inferred"], [[3, 3, 1]])
        self.assertEqual(rows[1][-2:], ("inferred", 3))
        w[4] = 2
        self.assertRaises(ValueError, analyze, rx, tx, w)

    @unittest.skipUnless(
        all(
            (ROOT / ("m2-controller-202612" + n) / "probe01/info.json").exists()
            for n in PINS
        ),
        "needs four M2T1 archives",
    )
    def test_archives(self):
        data = [audit(n) for n in PINS]
        self.assertEqual([x["direct"] for x in data], [90050, 90066, 90000, 90000])
        self.assertEqual([x["skip"] for x in data], [28, 29, 0, 0])
        self.assertEqual(data[1]["inferred"], [[134247, 66903, 134244]])
        expired = [e for x in data for e in x["expired"]]
        self.assertEqual(len(expired), 19)
        self.assertEqual(
            [e["tick"] for e in expired if e["next_skipped"]], [24675, 24676]
        )
        self.assertEqual(
            [e["tick"] for e in expired if e["after_locked_ns"] > 0],
            [75610, 3540, 24322],
        )
