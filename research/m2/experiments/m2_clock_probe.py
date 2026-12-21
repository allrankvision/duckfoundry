"""Local UNO Q EDK object audit. Never link a runnable image or access a device."""

import json
import re
import struct
import subprocess
import tempfile
from pathlib import Path

from m2_tx_review import CORE, EVENTS, HERE, checked

BOARD = CORE.parents[1] / "variants/arduino_uno_q_stm32u585xx"
TOOLS = CORE.parents[2] / "zephyr_arm-zephyr-eabi_1.0.1_9d3fa5dfe09e92c4/bin"


def audit(spans=(), *, irq=False):
    if (not spans and not irq) or any(
        type(n) is not int or not 0 < n <= 20001 for n in spans
    ):
        raise ValueError("invalid handoff span")
    inc = BOARD / "llext-edk/include/zephyr/include"
    gen = inc / "generated/zephyr"
    config = (gen / "autoconf.h").read_text()
    dt = (gen / "devicetree_generated.h").read_text()

    def tool(name, *args, allow=False):
        result = subprocess.run(
            [TOOLS / ("arm-zephyr-eabi-" + name), *args],
            capture_output=True,
            check=False,
            text=True,
            timeout=45,
        )
        if result.returncode and not allow:
            raise RuntimeError(result.stderr[-1200:])
        return result

    def undefined(obj):
        return sorted(
            line.split()[-1] for line in tool("nm", "-u", obj).stdout.splitlines()
        )

    def macro(name):
        m = re.search(r"^#define " + name + r"[ \t]+(\w+)", dt, re.MULTILINE)
        if not m:
            raise ValueError(name)
        return m[1]

    result = {
        "watchdog_config": bool(
            re.search(r"^#define CONFIG_WATCHDOG 1$", config, re.MULTILINE)
        ),
        "device_tested": False,
        "independent_stop_verified": False,
    }
    with tempfile.TemporaryDirectory() as folder:
        tmp = Path(folder)
        (tmp / "times.inc").write_text("".join(f"ROW({n})\n" for n in spans))
        common = [
            "-Os",
            "-std=gnu++17",
            "-c",
            "-DM2_EDK_INSPECT",
            f"-imacros{gen}/autoconf.h",
            f"-imacros{inc}/zephyr/toolchain/zephyr_stdint.h",
            f"@{BOARD}/machine_flags.txt",
            f"@{BOARD}/cxxflags.txt",
            "-fno-exceptions",
            "-fno-rtti",
            f"-iprefix{BOARD}",
            f"@{BOARD}/includes.txt",
            "-I",
            tmp,
            HERE / "m2_clock_probe.cpp",
        ]
        if irq:
            obj = tmp / "irq.o"
            tool(
                "g++",
                *common[:-1],
                "-fstack-usage",
                HERE / "m2_alarm_irq.cpp",
                "-o",
                obj,
            )
            info = {
                "imports": undefined(obj),
                "stack": (tmp / "irq.su").read_text().splitlines(),
            }
            for mode in ("static", "dynamic"):
                dst = tmp / "irq.rel"
                tool("ld", "-r", "-T", BOARD / ("syms-" + mode + ".ld"), obj, "-o", dst)
                info[mode] = undefined(dst)
            info["instructions"] = tool("objdump", "-drC", obj).stdout
            result["irq"] = info
            return result
        for label in ("timer", "iwdg", "wwdg", "counter_servo", "counter_matrix"):
            obj = tmp / (label + ".o")
            info = {}
            result[label] = info
            args = []
            if label != "timer":
                node = macro("DT_N_NODELABEL_" + label)
                info["ordinal"] = int(macro(node + "_ORD"))
                info["okay"] = bool(
                    re.search("^#define " + node + "_STATUS_okay 1$", dt, re.MULTILINE)
                )
                args = [f"-DM2_NODE={label}"]
            compiled = tool("g++", *args, *common, "-o", obj, allow=True)
            if compiled.returncode:
                if label != "wwdg" or "__device_dts_ord_" + str(
                    info["ordinal"]
                ) + "’ was not declared" not in compiled.stderr.replace("'", "’"):
                    raise RuntimeError(compiled.stderr[:1300])
                info["undeclared"] = True
                continue
            info["imports"] = undefined(obj)
            for mode in ("static", "dynamic"):
                dst = tmp / "check.rel"
                tool("ld", "-r", "-T", BOARD / ("syms-" + mode + ".ld"), obj, "-o", dst)
                info[mode] = undefined(dst)
        raw = tmp / "ticks.bin"
        tool("objcopy", "-O", "binary", "-j", ".m2table", tmp / "timer.o", raw)
        pairs = list(struct.iter_unpack("<qq", raw.read_bytes()))
        if pairs != [
            ((s + 99) // 100, (s - 1) // 100 if s > 100 else -1) for s in spans
        ]:
            raise ValueError("tick conversion")
        result["samples"] = len(spans)
        result["ceil_late"] = sum(
            a * 100 > s for s, (a, b) in zip(spans, pairs, strict=True)
        )
        result["early_us"] = (
            [
                min(
                    s - b * 100
                    for s, (a, b) in zip(spans, pairs, strict=True)
                    if b >= 0
                ),
                max(
                    s - b * 100
                    for s, (a, b) in zip(spans, pairs, strict=True)
                    if b >= 0
                ),
            ]
            if any(b >= 0 for a, b in pairs)
            else None
        )
    return result


if __name__ == "__main__":
    data = checked(
        EVENTS, "ac3831404884bd32aa589e9c189ab5ed58985dd0d8b2691903f675c59c2c55e6"
    )
    print(
        json.dumps(
            audit(
                [
                    e[2] - e[1]
                    for line in data.splitlines()
                    for e in json.loads(line)["events"]
                ]
            ),
            indent=2,
        )
    )
