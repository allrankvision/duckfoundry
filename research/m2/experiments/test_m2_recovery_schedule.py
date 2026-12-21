"""Keep timing estimates separate from actual self-contained controller tests."""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

import test_m2_start_pairs as fixture
from m2_recovery_schedule import split_headers
from m2_recovery_uart import replay
from m2_tx_review import YAW


@unittest.skipUnless(os.getenv("M2_SUPERVISOR_FW"), "requires candidate firmware headers")
class SplitSchedule(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        root = Path(tmp.name)
        cls.fw = Path(os.environ["M2_SUPERVISOR_FW"])
        fixture.flat_headers(root)
        split_headers(cls.fw, root)
        cls.exe = root / "bus"
        subprocess.run([os.getenv("CXX", "clang++"), "-std=c++17", "-DM2_OFFLINE_REPLAY",
                        "-I", str(root), "-I", str(cls.fw),
                        str(Path(__file__).with_name("m2_start_bus.cpp")),
                        "-o", str(cls.exe)], check=True)

    def branch(self, mode, horizon):
        data = []
        for i in range(114 + horizon):
            t = (2**32 - 1300000 + i*10000) % 2**32
            imu = (t - 500 - 10000*(i == 114)) % 2**32
            data.append(f"{i} {t} {imu} 0 0 -16384 0 0 0 0 0 0 68 0 0 0 0 -68 0 0 0 0 0 0\n")
        return list(map(int, subprocess.check_output(
            [self.exe, "113", mode, str(horizon)], input="".join(data), text=True).split()))

    def test_waits_for_all_off_before_rollback(self):
        for tick in (1, 14, 15):
            r = self.branch("short", tick)
            self.assertEqual((r[0], r[6], r[9], r[12]), (16, 0, tick, 0))
        self.assertEqual(self.branch("short", 16)[12], 1)
        for mode in ("missing", "drop_all", "short_power", "short_stuck"):
            r = self.branch(mode, 80)
            self.assertEqual((r[0], r[6], r[12]), (16, 0, 0))

    def test_terminal_and_repeated_short(self):
        for mode, end in (("short", 44), ("short_late", 59)):
            self.assertEqual(self.branch(mode, end-1)[6], 0)
            r = self.branch(mode, end)
            self.assertEqual((r[0], r[6], r[9], r[10], r[13]), (16, 1, 15, 14, 32767))

    @unittest.skipUnless(YAW.is_dir(), "requires yaw01 parser archive")
    def test_carry_and_cost(self):
        rows = replay(self.fw / "m2_local_bus.h", bounded=True, continuous=True).splitlines()
        carry, cost = {}, {}
        for row in rows:
            tag, *values = row.split()
            axis, *data = map(int, values)
            if tag == "carry":
                wrap, kind, delay, accepted, consumed, elapsed = data
                carry[axis, wrap, kind, delay] = accepted, consumed, elapsed
            elif tag == "wake":
                poll, late, ok, duration = data
                self.assertEqual(ok, int(late == 0))
                self.assertEqual(duration, 1190 + late)
            else:
                self.assertEqual(tag, "restore")
                adjacent, elapsed = data
                cost[axis, adjacent] = elapsed
        self.assertEqual(len(rows), 298)
        for axis in range(15):
            for wrap in (0, 1):
                for kind, delay, ok, read in ((1, 9500, 0, 7), (3, 9500, 1, 14),
                                              (1, 10100, 1, 7), (2, 10100, 0, 14),
                                              (1, 11040, 1, 7), (1, 11041, 0, 6)):
                    self.assertEqual(carry[axis, wrap, kind, delay], (ok, read, 1270))
        for axis in range(14):
            self.assertEqual((cost[axis, 0], cost[axis, 1]), (4900, 6090))

    @unittest.skipUnless(YAW.is_dir(), "requires yaw01 parser archive")
    def test_remaining_time_keeps_final_cutoff(self):
        args = dict(bounded=True, continuous=True)
        raw = replay(self.fw / "m2_local_bus.h", **args).splitlines()
        adjusted = replay(self.fw / "m2_local_bus.h", remaining=True, **args).splitlines()
        self.assertEqual(len(adjusted), len(raw))
        for old, new in zip(raw, adjusted):
            if not old.startswith("wake "):
                self.assertEqual(old, new)
                continue
            axis, poll, late, ok, elapsed = map(int, new.split()[1:])
            self.assertEqual(ok, int(poll == 1 or late == 0))
            self.assertEqual(elapsed, 1190 + (late if poll == 11 else 0))
