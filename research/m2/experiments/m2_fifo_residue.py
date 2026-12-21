"""Offline single-port interruption matrix for the archived yaw01 encoder."""

import json
import subprocess
import tempfile
from pathlib import Path

import m2_tx_review as tx
from m2_fifo_veto import replace
from m2_off_wire import require


def run(sanitize=False):
    # tx.sources pins the same bus file and the Zephyr serial routines.
    source = tx.sources()
    bus = tx.checked(
        tx.YAW / "scs_bus.h",
        "d9534f4c65f719a70e44decdfed8197d61bae1088cd18fe9171aa25a5d7f7029",
    )
    source += tx.extract(
        bus, "static void setTorqueEnable(", "static void syncWriteGoalsFromDesPos"
    )
    stub = (
        (tx.HERE / "m2_tx_fixture.cpp")
        .read_text()
        .split("static void delayedFill()")[0]
    )
    stub = replace(
        stub,
        "static int uart_irq_tx_ready(int) { return 1; }",
        "static int uart_irq_tx_ready(int) { return allowance>0; }",
    )
    stub = replace(
        stub,
        "  fifo.insert(",
        "  n=min(n,allowance);assert(n>0);allowance-=n;\n  fifo.insert(",
    )
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        (root / "serial.inc").write_text(
            replace(stub, '#include "pinned_tx.inc"', source)
        )
        exe = root / "matrix"
        subprocess.run(
            [
                "clang++",
                "-std=c++17",
                "-DM2_OFFLINE_REPLAY",
                "-O1",
                *(
                    ["-fsanitize=address,undefined", "-fno-sanitize-recover=all"]
                    if sanitize
                    else []
                ),
                "-I",
                root,
                "-I",
                tx.HERE,
                Path(__file__).with_suffix(".cpp"),
                "-o",
                exe,
            ],
            check=True,
        )
        lines = subprocess.check_output([exe], text=True, timeout=10).splitlines()
    rows = {}
    for line in lines:
        a, b, c, d, data = line.split(" ", 4)
        rows[int(a), int(b)] = (int(c), int(d), bytes.fromhex(data))
    require(len(lines) == len(rows) == 342, "incomplete matrix")
    return rows


def audit(rows):
    goal = rows[113, 2][2]
    off = rows[0, 1][2]
    require(
        len(goal) == 113
        and goal[:7] == bytes([255, 255, 254, 109, 131, 42, 6])
        and sum(goal[2:]) % 256 == 255,
        "unexpected goal",
    )
    require(
        len(off) == 8
        and off[:7] == bytes([255, 255, 254, 4, 3, 40, 0])
        and sum(off[2:]) % 256 == 255,
        "unexpected release",
    )
    for cut in range(114):
        require(rows[cut, 0] == (0, 1, goal + off), "FIFO resume")
        require(rows[cut, 1] == (0, 1, goal[:cut] + off), "tail removal")
        require(rows[cut, 2] == (121 - cut, 0, goal[:cut]), "quarantine")
    return {
        "cuts": len(rows) // 3,
        "resume_full_goal_before_off": sum(
            r[2] == goal + off for (_, path), r in rows.items() if path == 0
        ),
        "discard_incomplete_prefix": sum(
            len(off) < len(r[2]) < len(goal) + len(off)
            for (_, path), r in rows.items()
            if path == 1
        ),
        "isolated_off_not_forwarded": sum(
            not r[1] and r[0] >= len(off) for (_, path), r in rows.items() if path == 2
        ),
        "hardware_clearance": False,
    }


if __name__ == "__main__":
    print(json.dumps(audit(run())))
