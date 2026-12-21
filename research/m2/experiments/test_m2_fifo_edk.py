import subprocess
import tempfile
import unittest
from pathlib import Path

import m2_fifo_edk as edk
from m2_fifo_payload import expected


class QueueCheck(unittest.TestCase):
    def test_wrap_and_short_reads(self):
        with tempfile.TemporaryDirectory() as folder:
            exe = Path(folder) / "wrap"
            subprocess.run(
                [
                    "c++",
                    "-std=c++17",
                    "-Wall",
                    "-Wextra",
                    "-Werror",
                    "-DM2_OFFLINE_REPLAY",
                    edk.HERE / "m2_fifo_wrap.cpp",
                    "-o",
                    exe,
                ],
                check=True,
            )
            self.assertEqual(
                subprocess.check_output([exe], input=expected(0, 0), timeout=10),
                b"2048 complete, 128 truncated\n",
            )

    @unittest.skipUnless(
        (edk.BOARD / "syms-static.ld").is_file() and edk.TOOLS.exists(),
        "local UNO Q EDK",
    )
    def test_queue_objects(self):
        results = edk.audit()
        self.assertEqual(results["ARDUINO_API_SERIAL_BUFFER_SIZE"], 1024)
        self.assertFalse(results["hardware_tested"])
        for variant in ("stack", "scratch"):
            r = results[variant]
            self.assertEqual(r["static"], [])
            self.assertEqual(r["dynamic"], [])
            self.assertIn("ring_buf_peek", r["imports"])
            self.assertGreater(r["text_bytes"], 0)
            self.assertGreater(r["stack_bytes"], 0)
        self.assertLess(
            results["scratch"]["stack_bytes"], results["stack"]["stack_bytes"]
        )

    def test_ram_timing(self):
        import m2_fifo_timing as timing

        with tempfile.TemporaryDirectory() as folder:
            exe = Path(folder) / "timing"
            subprocess.run(
                [
                    "c++",
                    "-Wall",
                    "-Werror",
                    "-std=c++17",
                    "-DM2_OFFLINE_REPLAY",
                    edk.HERE / "m2_fifo_timing_test.cpp",
                    "-o",
                    exe,
                ],
                check=True,
            )
            raw = subprocess.check_output(
                [exe, "binary"], input=expected(0, 0), timeout=10
            )
        result = timing.review(raw)
        self.assertFalse(result["hardware_clearance"])
        self.assertEqual(len(result["groups"]), 8)
        for name, s in result["groups"].items():
            self.assertEqual(s["packets"], 112 if name.endswith("/wrap") else 912)
            self.assertEqual(s["max_initial"], 5)
            self.assertEqual(s["max_later"], 453 if name.startswith("1/") else 61)
        for bad in (
            raw[:-1],
            raw[: timing.ROW.size] + raw[: -timing.ROW.size],
            bytes(4) + raw[4:],
            raw[:-1] + b"\x01",
        ):
            with self.assertRaises(ValueError):
                timing.review(bad)

    @unittest.skipUnless(
        (edk.BOARD / "syms-static.ld").is_file() and edk.TOOLS.exists(),
        "local UNO Q EDK",
    )
    def test_ram_dependencies(self):
        report = edk.audit(timing=True)["timing"]
        self.assertEqual(report["static"], [])
        self.assertEqual(report["dynamic"], [])
        self.assertEqual(
            set(report["imports"]),
            {
                "memcmp",
                "memset",
                "ring_buf_get",
                "ring_buf_put",
                "ring_buf_peek",
                "sys_clock_cycle_get_64",
            },
        )
        self.assertGreater(report["stack_bytes"], 0)
