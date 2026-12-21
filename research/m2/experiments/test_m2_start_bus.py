"""Run the host adapter using candidate firmware headers and flat fixture data."""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

import test_m2_start_pairs as fixture
from m2_short_recovery import variant


@unittest.skipUnless(os.getenv("M2_SUPERVISOR_FW"), "requires candidate bus headers")
class StartBus(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        root = Path(folder.name)
        fixture.flat_headers(root)
        fw = Path(os.environ["M2_SUPERVISOR_FW"])
        cls.binary = root / "bus"
        cls.recovery = root / "recovery"
        for binary in (cls.binary, cls.recovery):
            if binary == cls.recovery:
                (root / "m2_local_bus.h").write_text(variant(fw / "m2_local_bus.h"))
            subprocess.run([os.getenv("CXX", "c++"), "-std=c++17", "-DM2_OFFLINE_REPLAY",
                            "-I", str(root), "-I", str(fw),
                            str(Path(__file__).with_name("m2_start_bus.cpp")),
                            "-o", str(binary)], check=True)

    def branch(self, mode, offset=1000, *, recovery=False, horizon=None, gap=False):
        rows = []
        for i in range(114 + (horizon or 30)):
            t = (offset + i*10000 + (20000 if gap and i>=143 else 0)) % 2**32
            imu = (t-500-10000*(i == 114 and mode != "fresh")) % 2**32
            rows.append(f"{i} {t} {imu} 0 0 -16384 0 0 0 0 0 0 68 0 0 0 0 -68 0 0 0 0 0 0\n")
        args = [self.recovery if recovery else self.binary, "113", mode]
        if horizon:
            args.append(str(horizon))
        proc = subprocess.run(args, input="".join(rows),
                              capture_output=True, text=True)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        return proc.stdout.strip()

    def test_first_reference_and_fault_sequence(self):
        self.assertEqual(self.branch("fresh"), "reference")
        expected = "16 2 31 0 32767 16383 1 10000 140350 15 14 0"
        for mode in ("normal", "drop_first"):
            self.assertEqual(self.branch(mode), expected)
            self.assertEqual(self.branch(mode, 2**32-1140000), expected)
        self.assertEqual(self.branch("drop_pair"), "16 2 31 0 32767 16383 1 10000 150000 15 14 0")

    def test_no_false_closure(self):
        for mode, expected in {
            "drop_all": "16 2 60 1 0 0 0 10000 0 0 0 0",
            "missing": "16 2 31 0 16383 16383 0 10000 0 14 14 0",
            "bad_gain": "16 2 47 0 32767 16382 0 10000 0 15 13 0",
            "short": "16 2 60 0 32767 16383 0 10000 0 15 0 1",
            "stall": "0 0 0 1 0 0 0 0 0 0 0 0",
        }.items():
            with self.subTest(mode=mode):
                self.assertEqual(self.branch(mode), expected)

    def test_unchanged_without_short(self):
        for mode in ("normal", "fresh", "stall", "drop_first", "drop_pair",
                     "drop_all", "missing", "bad_gain"):
            self.assertEqual(self.branch(mode), self.branch(mode, recovery=True))

    def test_latched_recovery_and_full_rescan(self):
        for mode, elapsed, count, writes in (
            ("short", 290000, 1, 13), ("short_gain", 300000, 1, 14),
            ("short_late", 440000, 2, 13),
        ):
            with self.subTest(mode=mode):
                before = elapsed // 10000
                self.assertEqual(self.branch(mode, recovery=True, horizon=before).split()[6], "0")
                for offset in (1000, 2**32-1140000):
                    v = list(map(int, self.branch(mode, offset, recovery=True, horizon=50).split()))
                    self.assertEqual(v[0], 16)
                    self.assertEqual(v[3:], [0, 32767, 16383, 1, 10000, elapsed,
                                             15, 14, count, writes, 32767])

    def test_incomplete_cleanup_never_seals(self):
        for mode in ("short_stuck", "short_missing", "short_bad", "short_power"):
            with self.subTest(mode=mode):
                v = list(map(int, self.branch(mode, recovery=True, horizon=90).split()))
                self.assertEqual((v[0], v[6], v[8]), (16, 0, 0))
                self.assertLess(v[-1], 32767)
                self.assertEqual(v[3], int(mode == "short_power"))
                self.assertEqual(v[-2], 13 if mode in ("short_missing", "short_bad") else 0)

    def test_long_pause_requires_new_scan(self):
        at_gap = self.branch("short", recovery=True, horizon=30, gap=True).split()
        self.assertEqual(at_gap[6], "0")
        after = self.branch("short", recovery=True, horizon=44, gap=True).split()
        self.assertEqual((after[6], after[8]), ("1", "450000"))
