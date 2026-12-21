"""Compile archived functions into a fake port only. No deployment or I/O."""

import argparse
import hashlib
import json
import subprocess
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
YAW = ROOT / "runs/m2-controller-20261218-onsite/yaw01/sketch"
CORE = (
    ROOT
    / ".tools/unoq-bench-build/data/internal/arduino_zephyr_1.0.0_280fc2760e675f10/cores/arduino"
)
EVENTS = ROOT / "runs/m2-goal-p1commit-20261221/review.jsonl"


def checked(path, digest):
    data = path.read_bytes()
    if hashlib.sha256(data).hexdigest() != digest:
        raise ValueError(f"changed input {path.name}")
    return data.decode()


def extract(text, start, end):
    a = text.index(start)
    return text[a : text.index(end, a)]


def sources():
    core = checked(
        CORE / "zephyrSerial.cpp",
        "8ec1c12e9771e3a17a9d8a0fb59b22f091262ba105c7f6e60fb6e7eaec9e689f",
    )
    checked(
        CORE / "zephyrSerial.h",
        "40f88d2c2bb25f703acbac10d195167611ea2d8156fb7a02348044aef0ec24e6",
    )
    cfg = checked(
        YAW / "duck_config.h",
        "d533b5033f286848dfd5ce99b551ef2d0f53c38b956331729c7e6c7027756f4f",
    )
    bus = checked(
        YAW / "scs_bus.h",
        "d9534f4c65f719a70e44decdfed8197d61bae1088cd18fe9171aa25a5d7f7029",
    )
    local = checked(
        YAW / "measured_seat_session.h",
        "a9db9e1f7aecea0d9ed8df557f879a692ba79ab0dad4deed6b65d7b2a4344319",
    )
    checked(
        YAW / "sketch.ino",
        "a57dbd3af83554ec5729cbbb3c21152fe443d4ad64ca510abe587848ef74ba4d",
    )
    irq = extract(
        core,
        "void arduino::ZephyrSerial::IrqHandler()",
        "void arduino::ZephyrSerial::IrqDispatch",
    )
    # Same IRQ update, observe before the first byte of this invocation.
    irq = irq.replace(
        "if (!uart_irq_update(uart)) {",
        """int update=uart_irq_update(uart);
    observation->irq(generation,nowUs,update,tx.ringbuf.size(),update==1 ? uart_irq_tx_complete(uart) : 0);
    if (!update) {""",
    )
    return "\n".join(
        [
            extract(
                cfg, "static const uint8_t NUM_MOTORS", "// UNO Q hardware direction"
            ),
            irq,
            extract(
                core, "size_t arduino::ZephyrSerial::write", "#if DT_NODE_HAS_PROP"
            ),
            extract(bus, "static void packWordLE", "static int16_t hostWord"),
            extract(bus, "static uint16_t satPos", "static void scsWriteWord"),
            extract(
                bus,
                "static void syncWriteGoalsFromDesPos",
                "static void sendMotorDesPos",
            ),
            extract(bus, "static void readAllRegisters", "static void applyMotorFb"),
            extract(
                local,
                "static void output(const uint16_t* raw",
                "static void serviceGain",
            ),
        ]
    )


def fixture(sanitize=False):
    with tempfile.TemporaryDirectory() as temp:
        dst = Path(temp)
        (dst / "pinned_tx.inc").write_text(sources())
        exe = dst / "probe"
        flags = (
            ["-fsanitize=address,undefined", "-fno-sanitize-recover=all"]
            if sanitize
            else []
        )
        subprocess.run(
            [
                "clang++",
                "-DM2_OFFLINE_REPLAY",
                "-std=c++17",
                "-O1",
                *flags,
                "-I",
                dst,
                HERE / "m2_tx_fixture.cpp",
                "-o",
                exe,
            ],
            check=True,
        )
        return subprocess.check_output([exe], text=True, timeout=5)


def budget(events, overhead_us):
    """Nominal 1 Mbit/s 8N1, serialized, no speculation about device response."""
    if type(overhead_us) is not int or overhead_us < 0:
        raise ValueError("invalid allowance")
    spans = []
    for row in events:
        if len(row) != 5 or any(type(v) is not int or v < 0 for v in row):
            raise ValueError("bad timeline")
        _, start, limit, due, _ = row
        if not start < limit <= due:
            raise ValueError("invalid deadline")
        spans.append(limit - start)
    # A hypothetical immediate read of all present-state registers, not
    # confirmation of the goal (registers 42..47) or torque (40).
    elapsed = (113 + 23 + 15 * (10 + 6)) * 10 + overhead_us
    return {
        "events": len(spans),
        "elapsed_us": elapsed,
        "min_margin_us": min(spans) - elapsed,
        "late": sum(elapsed >= span for span in spans),
        "drive_verified": False,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sanitize", action="store_true")
    args = parser.parse_args()
    print(fixture(args.sanitize), end="")
    items = checked(
        EVENTS, "ac3831404884bd32aa589e9c189ab5ed58985dd0d8b2691903f675c59c2c55e6"
    )
    events = [e for line in items.splitlines() for e in json.loads(line)["events"]]
    for extra in (0, 38, 39, 100, 500, 1000, 2000):
        print(json.dumps(budget(events, extra)))
