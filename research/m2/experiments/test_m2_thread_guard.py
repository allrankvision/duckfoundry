import subprocess
import tempfile
import unittest
from pathlib import Path

import m2_thread_guard as guard
from test_m2_tick_replay import trial


class ThreadGuard(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.exe = Path(tmp.name) / "threaded"
        cls.serial = Path(tmp.name) / "serial"
        guard.build(cls.exe)
        guard.replay.build(cls.serial)

    def test_paused_owner(self):
        self.assertEqual(
            subprocess.check_output([self.exe, "--overlap"], text=True, timeout=10),
            "8 forced interleavings passed\n",
        )

    def test_inbox(self):
        self.assertEqual(
            subprocess.check_output([self.exe, "--inbox-test"], text=True, timeout=10),
            "10 inbox boundaries passed\n",
        )
        first, late, conflict = map(
            int,
            subprocess.check_output(
                [self.exe, "--inbox-race"], text=True, timeout=15
            ).split(),
        )
        self.assertEqual((first + late, conflict), (10000, 0))

    def test_unordered(self):
        counts = list(
            map(
                int,
                subprocess.check_output(
                    [self.exe, "--race"], text=True, timeout=15
                ).split(),
            )
        )
        self.assertEqual(len(counts), 3)
        self.assertEqual(sum(counts), 10000)

    def test_wrap_expiry_and_overwrite(self):
        base = (1 << 32) - 5000
        for delay, duplicate, reason in [(0, False, 0), (1, False, 6), (0, True, 9)]:
            rows = []
            for start, pick, sample, check, rx, cmd, frame, source in trial(
                base, check=74999 + delay
            ):
                batch = [(rx, cmd, frame, source)] if cmd else []
                if duplicate and cmd == 1:
                    batch *= 2
                rows.append((start, pick, sample, check, batch))
            result = guard.compare(self.serial, self.exe, base, rows)
            self.assertEqual(result["reason"], reason)
            self.assertFalse(result["hardware_clearance"])
