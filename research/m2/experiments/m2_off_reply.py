"""Replay yaw01 torque checks on a fake clock and UART only."""

import json
import subprocess
import tempfile
from pathlib import Path

from m2_tx_review import YAW, checked, extract


def replay(wire=False):
    bus = checked(
        YAW / "scs_bus.h",
        "d9534f4c65f719a70e44decdfed8197d61bae1088cd18fe9171aa25a5d7f7029",
    )
    local = checked(
        YAW / "measured_seat_session.h",
        "a9db9e1f7aecea0d9ed8df557f879a692ba79ab0dad4deed6b65d7b2a4344319",
    )
    live = json.loads(
        checked(
            YAW.parent / "live.json",
            "4c7f10d4f55bbc247978c27adc64a5f1f2e3fb60216f9f2f816bdfc7cd4b5b5c",
        )
    )
    if live["words"][9] != 15 or live["words"][14] != 1:
        raise ValueError("unexpected yaw01 summary")
    src = "\n".join(
        [
            extract(bus, "static void packWordLE", "static int16_t hostWord"),
            extract(
                bus, "static void scsWriteBuf", "static void syncWriteGoalsFromDesPos"
            ),
            extract(bus, "static uint16_t servoRxMask", "static int motorIndexById"),
            extract(bus, "static int16_t hostWord", "static uint16_t satPos"),
            extract(
                bus, "static void resetServoParser", "static bool servoCalibrateChecked"
            ),
            extract(bus, "static void readRegister(", "static bool pingServo("),
            extract(local, "static bool torque(int", "static bool sameGoal("),
        ]
    )
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        for name, digest in [
            (
                "duck_config.h",
                "d533b5033f286848dfd5ce99b551ef2d0f53c38b956331729c7e6c7027756f4f",
            ),
            (
                "protocol.h",
                "9e841b271ed727c951a69cb4503ae0962f655f0cc40fbd1031b1ecd9c0bb918e",
            ),
        ]:
            (root / name).write_text(checked(YAW / name, digest))
        (root / "Arduino.h").write_text("#include <stdint.h>\n")
        (root / "pinned.h").write_text(src)
        exe = root / "off"
        subprocess.run(
            [
                "clang++",
                "-std=c++17",
                "-I",
                tmp,
                str(Path(__file__).with_name("verify_m2_off_reply.cpp")),
                "-o",
                str(exe),
            ],
            check=True,
        )
        return subprocess.check_output(
            [str(exe)] + (["wire"] if wire else []), text=True
        )


if __name__ == "__main__":
    print(replay(), end="")
