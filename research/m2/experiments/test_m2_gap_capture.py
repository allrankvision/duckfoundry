"""Exercise ring wrap, simultaneous requests and loss using the native recorder."""

import os
import subprocess
import tempfile
import unittest
from pathlib import Path

if __package__:
    from . import m2_gap_review as review
else:
    import m2_gap_review as review


class Recorder(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.driver = Path(tmp.name) / "driver"
        subprocess.run(
            [
                os.environ.get("CXX", "c++"),
                "-std=c++17",
                "-Wall",
                "-Wextra",
                "-Werror",
                str(Path(__file__).with_suffix(".cpp")),
                "-o",
                str(cls.driver),
            ],
            check=True,
        )

    def capture(self, mode):
        path = self.driver.parent / (mode + ".csv")
        subprocess.run([self.driver, path, mode], timeout=5, check=True)
        return path.read_bytes()

    def test_ring_and_end(self):
        windows, n = review.read_windows(
            self.capture("wrap"), "native", [3008, 3010, 3013, 3100], "peer"
        )
        self.assertEqual(n, 293)
        for key, start in ((3008, 1), (3010, 33), (3013, 33), (3100, 74)):
            actual = windows[key][review.ENQUEUE]
            self.assertEqual(
                actual,
                {i: (10 * i, 2 * i) for i in range(start, start + 512) if i % 2 == 0},
            )

    def test_overflow_records_actual_count(self):
        raw = self.capture("overflow")
        self.assertEqual(raw.split(b"\n", 1)[0], b"M2G1,native,512,128,131,128,585,293")
        with self.assertRaisesRegex(ValueError, "coverage"):
            review.read_windows(raw, "native", range(128), "peer")
