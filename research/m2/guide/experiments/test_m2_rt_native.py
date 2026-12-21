"""Test the on-device accounting and exact retry boundaries without device access."""

import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from m2_rt_probe import adapt_controller, adapt_reader, transform


class NativeProbe(unittest.TestCase):
    def test_native(self):
        compiler = shutil.which(os.environ.get("CXX", "c++"))
        if not compiler:
            self.skipTest("C++ compiler unavailable")
        with tempfile.TemporaryDirectory() as tmp:
            exe = Path(tmp) / "verify"
            subprocess.run(
                [
                    compiler,
                    "-std=c++17",
                    "-Wall",
                    "-Wextra",
                    "-Werror",
                    str(Path(__file__).with_name("verify_rt.cpp")),
                    "-o",
                    str(exe),
                ],
                check=True,
            )
            subprocess.run([str(exe)], check=True)

    def test_wrong_inputs(self):
        for patch in (adapt_controller, adapt_reader):
            with self.assertRaises(ValueError):
                patch("unexpected")
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "sketch/sketch.ino"
            path.parent.mkdir()
            path.write_text("cmd.mode == DISARM &&")
            with self.assertRaises(ValueError):
                transform(Path(tmp))
            self.assertEqual(path.read_text(), "cmd.mode == DISARM &&")
