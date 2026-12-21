"""Host-only failure injection into pinned yaw01 guard, release and runtime."""

import argparse
import subprocess
import tempfile
from pathlib import Path

from m2_tx_review import HERE, YAW, checked, extract


def source(early):
    local = checked(
        YAW / "measured_seat_session.h",
        "a9db9e1f7aecea0d9ed8df557f879a692ba79ab0dad4deed6b65d7b2a4344319",
    )
    cfg = checked(
        YAW / "duck_config.h",
        "d533b5033f286848dfd5ce99b551ef2d0f53c38b956331729c7e6c7027756f4f",
    )
    bus = checked(
        YAW / "scs_bus.h",
        "d9534f4c65f719a70e44decdfed8197d61bae1088cd18fe9171aa25a5d7f7029",
    )
    trip = extract(local, "static void release(){", "static bool torque(int")
    guard = extract(local, "unsigned low=255,lowID=0;", "Frame f{};")
    if early:
        old = "release();runtime.stop(reason);phase=8;"
        if trip.count(old) != 1 or guard.count("trip(51);") != 1:
            raise ValueError("unexpected fault path")
        trip = trip.replace(old, "runtime.stop(reason);phase=8;release();")
        guard = guard.replace("trip(51);", "").replace(
            "words[39]=(hot<<8)|high;", "words[39]=(hot<<8)|high;trip(51);"
        )
    return "\n".join(
        [
            extract(
                cfg, "static const uint8_t NUM_MOTORS", "// UNO Q hardware direction"
            ),
            extract(bus, "static void packWordLE", "static int16_t hostWord"),
            extract(bus, "static uint16_t satPos", "static void sendMotorDesPos"),
            extract(
                local,
                "#pragma once\n#include <stdint.h>\n#include <math.h>",
                "#include <new>",
            ),
            "using namespace m2local; constexpr bool holdOnlyBuild=false;",
            extract(
                local,
                "static Runtime runtime(holdOnlyBuild);",
                "static uint16_t anchor",
            ),
            trip,
            extract(
                local,
                "static void output(const uint16_t* raw",
                "static void serviceGain",
            ),
            "static void check(){",
            guard,
            "}",
            "static void submit(const uint16_t* raw,uint32_t& writes){",
            extract(local, "output(raw,writes);", "else if(first){"),
            "}",
        ]
    )


def simulate(sanitize=False):
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp)
        for early in (False, True):
            (path / "pinned_trip.h").write_text(source(early))
            exe = path / "trip"
            flags = (
                ["-fsanitize=address,undefined", "-fno-sanitize-recover=all"]
                if sanitize
                else []
            )
            subprocess.run(
                [
                    "clang++",
                    "-std=c++17",
                    "-DM2_OFFLINE_REPLAY",
                    f"-DEARLY={int(early)}",
                    "-O1",
                    *flags,
                    "-I",
                    tmp,
                    HERE / "m2_tx_trip.cpp",
                    "-o",
                    exe,
                ],
                check=True,
            )
            yield subprocess.check_output([exe], text=True, timeout=8).strip()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sanitize", action="store_true")
    for line in simulate(parser.parse_args().sanitize):
        print(line)
