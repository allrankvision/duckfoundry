"""Exercise the archived rt02 transport against the offline restart guard."""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

from m2_window_trace import LIB, read_source, replace

HERE = Path(__file__).resolve().parent
ARCHIVE = HERE.parent / "runs/m2-controller-20261219-p0-rt02/probe01/sketch"


def run(sanitize=False, *, trace=False):
    data = read_source(ARCHIVE)
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        for name in ("Arduino.h", "Arduino_RPClite.h", "zephyr/kernel.h", "zephyr/sys/atomic.h"):
            target = root / name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.touch()
        lib = root / LIB
        for name, content in data.items():
            if name.startswith(LIB):
                target = root / name
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(content)
        # Count actual entry to Link::poll, including calls by write().
        source = lib / "seriallink/link.cpp"
        signature = "uint32_t Link::poll(uint32_t now) {"
        source.write_text(replace(source.read_text(), signature,
                                  signature + "\n    ++::poll_entries;"))
        source.write_text("extern unsigned poll_entries;\n" + source.read_text())
        if trace:
            from m2_rx_cycle import instrument
            instrument(lib)
        exe = root / "probe"
        flags = ["-fsanitize=address,undefined", "-fno-sanitize-recover=all"] if sanitize else []
        if trace:
            flags.append("-DM2_RX_TRACE")
        subprocess.run([
            os.getenv("CXX", "c++"), "-std=c++17", "-Wall", "-Wextra", "-Werror",
            "-O1", "-pthread", "-DM2_OFFLINE_REPLAY", *flags, "-I", root, "-I", lib,
            HERE / "m2_serial_restart.cpp", *sorted((lib / "seriallink").glob("*.cpp")),
            "-o", exe,
        ], check=True)
        return subprocess.check_output([exe], text=True, timeout=15)


class SerialRestart(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.lines = run().splitlines()

    def test_reset_and_launch_order(self):
        self.assertEqual(len(self.lines), 126)
        cases = [(age, nonce, phase)
                 for age in (1000, 10000, 19999, 20000, 20001)
                 for nonce in (223, 224) for phase in range(12)]
        for (age, nonce, phase), line in zip(cases, self.lines[:120], strict=True):
            with self.subTest(age=age, nonce=nonce, phase=phase):
                reset = phase not in (0, 7, 9)
                taken = age <= 20000 and phase != 1
                launched = taken and phase in (0, 3, 4, 7, 8, 10)
                completed = launched and phase != 3
                self.assertEqual(list(map(int, line.split())), [
                    phase, nonce, age, 17 if reset else 0, reset, taken,
                    launched, completed, completed and not reset,
                ])

    def test_idle_session(self):
        for ms, line in zip((10, 75, 250, 3999, 4000, 4001), self.lines[120:], strict=True):
            self.assertEqual(line, f"quiet {ms} {int(ms >= 4000)} {int(ms < 4000)}")


if __name__ == "__main__":
    print(run(True), end="")
