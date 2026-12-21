import subprocess
import tempfile
import unittest
from pathlib import Path

import m2_alarm_port as port
import m2_clock_probe as clock


class AlarmPort(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.exe = port.build(Path(tmp.name))

    def test_irq_and_late_write(self):
        cases = subprocess.check_output([self.exe, "--cases"], text=True, timeout=8)
        rows = {
            int(s.split()[0]): tuple(map(int, s.split()[1:]))
            for s in cases.splitlines()
        }
        self.assertEqual(len(rows), 10)
        # veto, target writes, off attempts, blocked, fault number
        for i in (0, 10):
            self.assertEqual(rows[i], (0, 1, 0, 0, 0))
        for i in (1, 3, 9):
            self.assertEqual(rows[i], (1, 0, 1, 0, 68))
        for i in (4, 5):
            self.assertEqual(rows[i], (0, 1, 1, 0, 68))
        for i in (6, 7):
            self.assertEqual(rows[i], (0, 1, 0, 1, 0))
        self.assertEqual(rows[8], (1, 0, 1, 1, 68))

    def test_clock_phase_and_exact_fit(self):
        values = [1, 99, 100, 101, 1129, 1130, 1131, 20001]
        out = subprocess.check_output(
            [self.exe], text=True, input=" ".join(map(str, values)), timeout=5
        )
        self.assertEqual(out.splitlines(), [f"{i} 99" for i in values])
        for n in (0, 20002):
            self.assertNotEqual(
                subprocess.run(
                    [self.exe], text=True, input=str(n), timeout=5
                ).returncode,
                0,
            )

    @unittest.skipUnless(
        (clock.BOARD / "syms-static.ld").is_file() and clock.TOOLS.exists(),
        "local UNO Q EDK",
    )
    def test_object_imports(self):
        info = clock.audit(irq=True)
        irq = info["irq"]
        self.assertEqual(
            irq["imports"],
            ["k_timer_init", "sys_clock_cycle_get_64", "z_impl_k_timer_start"],
        )
        self.assertEqual(irq["static"], [])
        self.assertEqual(irq["dynamic"], [])
        self.assertIn("ldaex", irq["instructions"])
        self.assertIn("stlex", irq["instructions"])
        self.assertFalse(info["independent_stop_verified"])
        self.assertFalse(info["device_tested"])
