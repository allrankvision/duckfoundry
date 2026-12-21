import unittest
from m2_tx_review import YAW
from m2_off_reply import replay


@unittest.skipUnless(YAW.is_dir(), "requires local yaw01 archive")
class OffReplies(unittest.TestCase):
    def test_order_and_cutoff(self):
        rows = [list(map(int, line.split())) for line in replay().splitlines()]
        self.assertEqual(len(rows), 240)
        axes = {r[0] for r in rows}
        self.assertEqual(len(axes), 15)
        for axis in axes:
            cases = {
                case: (ok, tries, us, count, unique)
                for sid, case, ok, tries, us, count, unique in rows
                if sid == axis
            }
            self.assertEqual(set(cases), set(range(16)))
            self.assertEqual(
                {c for c, v in cases.items() if v[0]}, {1, 4, 5, 6, 12, 13, 14, 15}
            )
            self.assertEqual({c for c, v in cases.items() if v[-1]}, {1, 13, 14})
            self.assertEqual(cases[6], (1, 2, 1700, 14, 0))
            self.assertEqual(cases[7], (0, 2, 1700, 14, 0))
            self.assertEqual(cases[5], (1, 1, 200, 7, 0))
            self.assertEqual(cases[13], cases[1])
