import tarfile
import unittest

import numpy as np
from m2_replay_profile import model_gains, phase_errors
from m2_settling import ROOT

ORDER = (*range(10, 15), *range(30, 34), *range(20, 25))


class ReplayProfile(unittest.TestCase):
    def test_unknown_inputs(self):
        for name in ("unknown", "diag01", "yaw01"):
            with self.assertRaises(ValueError):
                model_gains(name, b"wrong header", ORDER)

    @unittest.skipUnless(
        (ROOT / "diag01" / "bench-files.tar.gz").exists(), "local archive required"
    )
    def test_archive_order(self):
        for name, yaw in (("diag01", 5), ("yaw01", 4)):
            with tarfile.open(ROOT / name / "bench-files.tar.gz") as tar:
                src = tar.extractfile("sketch/measured_seat_session.h").read()
            gain = model_gains(name, src, ORDER)
            np.testing.assert_array_equal(
                gain, [24, 24, 21, 24, 21, 24, 24, yaw, 24, 24, 24, 21, 24, 21]
            )
            with self.assertRaises(ValueError):
                model_gains(name, src, ORDER[:-1] + (34,))

    def test_phase_alignment(self):
        a = np.zeros((2000, 15))
        b = a.copy()
        b[800:1000, 1] = 2
        b[1200:, 1] = -3
        v = phase_errors(a, b, a, 1000)
        self.assertEqual(v["last"]["mae"][1], 2)
        self.assertEqual(v["hold0"]["mae"][1], 0)
        self.assertEqual(v["steady"]["measured_minus_target"][1], -3)
        self.assertEqual(v["steady"]["mae"][1], 3)
        for c, h in [(b[:-1], 1000), (b, 1001), (b, 913), (b * np.nan, 1000)]:
            with self.assertRaises(ValueError):
                phase_errors(a, c, a, h)
