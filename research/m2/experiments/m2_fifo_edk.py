"""Inspect non-runnable ARM objects, never open a serial port."""

import json
import re
import subprocess
import tempfile
from pathlib import Path

from m2_clock_probe import BOARD, HERE, TOOLS


def tool(name, *args):
    return subprocess.run(
        [TOOLS / ("arm-zephyr-eabi-" + name), *args],
        check=True,
        timeout=45,
        text=True,
        stdout=subprocess.PIPE,
    ).stdout


def audit(*, timing=False):
    inc = BOARD / "llext-edk/include/zephyr/include"
    cfg = inc / "generated/zephyr/autoconf.h"
    config = cfg.read_text()
    result = {"hardware_tested": False}
    for name in ("ARDUINO_API_SERIAL_BUFFER_SIZE", "ISR_STACK_SIZE"):
        result[name] = int(
            re.search(r"^#define CONFIG_" + name + r" (\d+)$", config, re.MULTILINE)[1]
        )
    with tempfile.TemporaryDirectory() as root:
        for variant in ("timing",) if timing else ("stack", "scratch"):
            obj = Path(root) / (variant + ".o")
            flags = ["-DM2_STACK_COPY"] if variant == "stack" else []
            tool(
                "g++",
                "-Os",
                "-std=gnu++17",
                "-c",
                "-DM2_EDK_INSPECT",
                "-DM2_OFFLINE_REPLAY",
                f"-imacros{cfg}",
                f"-imacros{inc}/zephyr/toolchain/zephyr_stdint.h",
                f"@{BOARD}/machine_flags.txt",
                f"@{BOARD}/cxxflags.txt",
                "-fno-exceptions",
                "-fno-rtti",
                f"-iprefix{BOARD}",
                f"@{BOARD}/includes.txt",
                "-fstack-usage",
                *flags,
                HERE / ("m2_fifo_timing.cpp" if timing else "m2_fifo_edk.cpp"),
                "-o",
                obj,
            )
            report = result[variant] = {}
            report["imports"] = [
                r.split()[-1] for r in tool("nm", "-u", obj).splitlines()
            ]
            report["stack"] = obj.with_suffix(".su").read_text().splitlines()
            report["sizes"] = tool("size", "-A", obj).splitlines()[1:]
            symbol = "m2tx::measure(" if timing else "inspect_goal("
            (frame,) = [row for row in report["stack"] if symbol in row]
            _, count, kind = frame.split("\t")
            if kind != "static":
                raise ValueError("non-static frame")
            report["stack_bytes"] = int(count)
            (text,) = [r.split()[1] for r in report["sizes"] if r.startswith(".text ")]
            report["text_bytes"] = int(text)
            report["instructions"] = tool("objdump", "-drC", obj)
            for mode in ("static", "dynamic"):
                dst = Path(root) / "inspect.rel"
                tool("ld", "-r", "-T", BOARD / f"syms-{mode}.ld", obj, "-o", dst)
                report[mode] = tool("nm", "-u", dst).split()
    return result


if __name__ == "__main__":
    print(json.dumps(audit(), indent=2))
