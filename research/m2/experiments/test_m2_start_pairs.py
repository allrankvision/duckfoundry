"""Offline C++ supervisor checks. Set M2_SUPERVISOR_FW to the firmware headers."""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest


def flat_headers(root):
    # Fixed synthetic flat soles, with no motion data or calibration.
    basis = "{{1,0,0},{0,1,0},{0,0,1}}"
    link = "{-1,{0,0,0}," + basis + "}"
    sole = "{-1,{0,0,-.068f},{{0,0,-1},{0,1,0},{1,0,0}}}"
    leg = "{" + ",".join([link]*5 + [sole]) + "}"
    (root / "m2_local_data.h").write_text(
        "constexpr V accOffset{}, gyroOffset{};\n"
        "constexpr Link legs[2][6]={" + leg + "," + leg + "};\n")
    (root / "m2_local_skill.h").write_text(
        "constexpr V headUp={0,0,1};\n"
        "constexpr Link neck[4]{}; constexpr double bias[14]{};\n"
        "constexpr int16_t motion[2007][14]{};\n")


@unittest.skipUnless(os.getenv("M2_SUPERVISOR_FW"), "requires candidate supervisor headers")
class StartPairs(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        root = Path(folder.name)
        flat_headers(root)
        cls.binary = root / "pairs"
        subprocess.run([os.getenv("CXX", "c++"), "-std=c++17", "-I", str(root),
                        "-I", os.environ["M2_SUPERVISOR_FW"],
                        str(Path(__file__).with_name("m2_start_pairs.cpp")),
                        "-o", str(cls.binary)], check=True)

    def trace(self, offset=0):
        for i in range(80):
            sample = (offset + i*10000) % 2**32
            imu = (sample - 500 - 10000*(i == 74)) % 2**32
            yield f"{i} {sample} {imu} 0 0 -16384 0 0 0 0 0 0 68 0 0 0 0 -68 0 0 0 0 0 0\n"

    def run_probe(self, rows):
        return subprocess.run([self.binary], input="".join(rows), capture_output=True, text=True)

    def test_isolated_branches_and_rollover(self):
        results = []
        for offset in (1000, 2**32-735000):
            p = self.run_probe(self.trace(offset))
            self.assertEqual(p.returncode, 0, p.stderr)
            results.append(p.stdout)
            lines = p.stdout.splitlines()
            self.assertEqual(len(lines), 79)
            self.assertEqual(lines[72:76], ["72 4 1 0 0", "73 4 1 16 1",
                                            "74 0 0 0 0", "75 4 1 0 0"])
        self.assertEqual(*results)

    def test_incomplete_or_discontinuous(self):
        rows = list(self.trace(1000))
        for data in ([], rows[:1], rows[:5]+rows[6:], rows+["invalid"]):
            self.assertNotEqual(self.run_probe(data).returncode, 0)
