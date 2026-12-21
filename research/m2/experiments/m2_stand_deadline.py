"""Historical replay only. Infer requests from observed edges, never issue them."""

import json
import os
import subprocess
import tempfile
from pathlib import Path

from m2_settling import INDEX, NAMES, ROOT, counts, read, require, sample


def run(*, hold_inputs=False):
    pins = {
        p.split(ROOT.name + "/", 1)[1]: h
        for h, p in (
            line.split(maxsplit=1)
            for line in read(ROOT / "evidence.sha256", INDEX).decode().splitlines()
        )
        if ROOT.name + "/" in p
    }
    code = read(
        ROOT / "yaw01/sketch/measured_seat_session.h",
        "a9db9e1f7aecea0d9ed8df557f879a692ba79ab0dad4deed6b65d7b2a4344319",
    ).decode()
    result = []
    with tempfile.TemporaryDirectory() as d:
        folder = Path(d)
        (folder / "session.h").write_text("\n".join(code.splitlines()[195:2833]))
        exe = folder / "audit"
        subprocess.run(
            [
                os.getenv("CXX", "c++"),
                "-std=c++17",
                "-O2",
                "-DM2_OFFLINE_REPLAY",
                *(["-DM2_HOLD_INPUTS"] if hold_inputs else []),
                "-I",
                d,
                str(Path(__file__).with_suffix(".cpp")),
                "-o",
                str(exe),
            ],
            check=True,
        )
        for name in NAMES:
            path = name + "/trace.json"
            rows = json.loads(read(ROOT / path, pins[path]))["rows"]
            payload = "".join(
                sample(r)
                + f" {int(r['enabled'])} {int(not r['enabled'] and n['enabled'])}\n"
                for r, n in zip(rows, rows[1:] + rows[-1:], strict=True)
            )
            lines = subprocess.check_output(
                [str(exe)], input=payload, text=True
            ).splitlines()
            current = None
            for i, (r, line) in enumerate(zip(rows, lines, strict=True)):
                a = list(map(float, line.split()))
                seq, phase, error, held, q, age, imu, reject, fade = map(int, a[:9])
                require(
                    seq == r["seq"] == rows[0]["seq"] + i
                    and not (r["enabled"] and r["watchdog"]),
                    "sequence",
                )
                if phase == 2 and current is None:
                    current = {
                        "name": name,
                        "start": seq,
                        "outputs": 0,
                        "mismatch": 0,
                        "peak": 0,
                    }
                    result.append(current)
                if current is None:
                    continue
                require(
                    r["posture_status"]
                    == [263, 263, 257, 257, 257, 257, 258, 259, 260, 265, 265, 264][
                        phase
                    ],
                    "phase disagreement",
                )
                if a[16]:
                    # Feedback contains the target consumed on the preceding tick.
                    differences = [
                        abs(x - y)
                        for x, y in zip(
                            counts(rows[i + 1]["targets"], 4095 / 360, 15),
                            map(int, a[17:32]),
                            strict=True,
                        )
                    ]
                    if any(differences):
                        current.setdefault("diff_phase", {}).setdefault(phase, seq)
                    current["outputs"] += 1
                    current["mismatch"] += int(any(differences))
                    current["peak"] = max(current["peak"], max(differences))
                if phase == 6:
                    if hold_inputs:
                        fresh, slow, geometry = map(bool, a[32:])
                        current.setdefault("hold", []).append(
                            {
                                "seq": seq,
                                "held_us": held,
                                "imu_us": r["imu_us"],
                                "fresh": fresh,
                                "slow": slow,
                                "geometry": geometry,
                                "quiet": bool(q),
                                "speed": a[9],
                                "gyro": a[10:13],
                                "dwell_us": min(age, imu) if q and fresh else 0,
                            }
                        )
                    if impossible(held, q, age, fade) and "lost" not in current:
                        current["lost"] = {
                            "seq": seq,
                            "held_us": held,
                            "speed": a[9],
                            "xyz": a[10:13],
                            "flat": bool(a[13]),
                            "height_mm": a[14],
                            "head_deg": a[15],
                        }
                    if fade:
                        current.setdefault(
                            "fade", [seq, held, reject, min(age, imu) if q else 0]
                        )
                if phase == 7:
                    current.setdefault("down", seq)
                if phase == 10:
                    current.setdefault("off", seq)
                if phase in (0, 1, 11):
                    current["end"] = [seq, error, r["posture_status"]]
                    current = None
            require(current is None, "incomplete cycle")
    return result


def impossible(held, quiet, age, fading):
    # Even ideal IMU timing cannot exceed the sample-clock dwell.
    # A qualified fade can continue past the deadline.
    return not fading and held - (age if quiet else 0) >= 2500000


if __name__ == "__main__":
    print(json.dumps(run()))
