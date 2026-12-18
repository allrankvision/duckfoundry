"""Host-only C++ regression harness. No board I/O or recorded calibration."""

import os
from pathlib import Path
from subprocess import run
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parent


def fixtures(folder, *, flat):
    # Artificial rigid links. The estimated sole is low, with
    # either flat feet or one small fixed tilt for the alignment test. No gait data.
    identity = "{{1,0,0},{0,1,0},{0,0,1}}"
    link = "{-1,{0,0,0}," + identity + "}"
    last = "{-1,{0,0,-.068f},{{.12187f,0,-.99255f},{0,1,0},{.99255f,0,.12187f}}}"
    if flat:
        last = "{-1,{0,0,-.068f},{{0,0,-1},{0,1,0},{1,0,0}}}"
    leg = "{" + ",".join([link] * 5 + [last]) + "}"
    (folder / "m2_local_data.h").write_text(
        "constexpr V accOffset{}, gyroOffset{};\n"
        "constexpr Link legs[2][6]={" + leg + "," + leg + "};\n"
    )
    neck = "{10,{0,0,0}," + identity + "}"
    (folder / "m2_local_skill.h").write_text(
        "constexpr V headUp={0,0,1};\n"
        "constexpr Link neck[4]={" + ",".join([neck] * 4) + "};\n"
        "constexpr double bias[14]{};\n"
        "constexpr int16_t motion[2007][14]{};\n"
    )
    q = [0.0] * 15
    q[3], q[8] = 768 * 360 / 4095, -768 * 360 / 4095
    return " ".join(map(str, [0, 0, -16384, 0, 0, 0, *q])) + "\n"


def main():
    with TemporaryDirectory() as tmp:
        folder = Path(tmp)
        for name in ("bus_wait", "local_gains", "local_runtime", "local_faults", "bus"):
            seed = fixtures(folder, flat=name != "local_faults")
            exe = folder / name
            run(
                [
                    os.getenv("CXX", "c++"),
                    "-std=c++17",
                    "-Wall",
                    "-Werror",
                    "-O2",
                    "-I",
                    folder,
                    "-I",
                    ROOT / "firmware",
                    ROOT / f"verify_m2_{name}.cpp",
                    "-o",
                    exe,
                ],
                check=True,
                cwd=folder,
            )
            for args in [[str(i)] for i in range(9)] if name == "bus" else [[]]:
                run([exe, *args], input=seed, text=True, check=True, cwd=folder)


if __name__ == "__main__":
    main()
