import tempfile
import unittest
from pathlib import Path

import m2_stock_expiry as expiry


@unittest.skipUnless(expiry.BASE.is_dir(), "requires pinned seat program")
class Expiry(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.exe = Path(tmp.name) / "test"
        expiry.build(cls.exe)

    def test_boundary(self):
        self.assertEqual(len(list(expiry.synthetic(self.exe))), 16)

    def test_old_basis_expires_first(self):
        first = 100000
        rows = [
            (first + 10000, 0, 0),
            (first + 20000, 0, 0),
            (first + 30000, 1, first + 10000),
        ]
        rows.extend((first + i * 10000, 0, 0) for i in range(4, 9))
        rows.append((first + 90000, 1, first + 80000))
        self.assertEqual(
            expiry.replay(self.exe, first, rows), [[0, 0, 0, 1], [9, 10, 80000, 0]]
        )

    def test_no_service_for_one_second(self):
        self.assertEqual(
            expiry.replay(self.exe, 5000, [(1005000, 0, 0)]), [[1, 3, 1000000, 0]] * 2
        )

    def test_stale_replacement_also_rejected(self):
        self.assertEqual(
            expiry.replay(self.exe, 100000, [(110000, 1, 35000)]),
            [[1, 10, 10000, 0]] * 2,
        )

    def test_bad_time(self):
        with self.assertRaises(ValueError):
            expiry.replay(self.exe, 5000, [(4500, 0, 0)])
