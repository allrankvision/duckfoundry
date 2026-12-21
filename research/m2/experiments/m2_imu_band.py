"""Offline angular-rate sensitivity in historical M2 holds.

A causal 100 Hz software filter is NOT a model of the QMI8658A silicon.
Keep raw geometry for the independent gate projection. Recompute fusion
in the controller replay and stop each branch at first output divergence.
"""

import json
import math
import subprocess
import tempfile
from pathlib import Path

import numpy as np
from m2_hold_gate import gate
from m2_settling import INDEX, NAMES, ROOT, counts, read, require, sample
from m2_stand_deadline import run

SESSION = "a9db9e1f7aecea0d9ed8df557f879a692ba79ab0dad4deed6b65d7b2a4344319"
BIAS = np.array([-0.8941666666667, 1.995625, -1.7625], dtype=np.float32)
KEYS = [
    "origin",
    "mode",
    "reset",
    "seq",
    "quiet",
    "filtered",
    "fade",
    "next_fade",
    "diff",
    "fault",
    "end",
    "phase",
    "next_phase",
    "rejected",
    "next_reject",
    "active",
    "next_active",
]


def pole(hz):
    """One-pole IIR. Exact half power at hz on a uniform 10 ms grid."""
    require(0 < hz < 50, "cutoff")
    a = 2 - math.cos(math.tau * hz / 100)
    return 1 / (a + math.sqrt(a * a - 1))


def filtered(stamps, values, hz, delay):
    require(
        len(stamps) > 0 and len(stamps) == len(values) and delay in (0, 1), "stream"
    )
    values = np.asarray(values, dtype=np.float32)
    require(values.shape == (len(stamps), 3) and np.isfinite(values).all(), "rate")
    out = values.copy()
    coefficient = pole(hz) if hz is not None else 0
    for i in range(1, len(stamps)):
        dt = (stamps[i] - stamps[i - 1]) % 2**32
        require(0 < dt <= 20000, "imu gap")
        a = coefficient ** (dt / 10000)
        out[i] = values[i] * (1 - a) + out[i - 1] * a
    if delay:
        out[1:] = out[:-1].copy()
    return out


def instrument(src):
    for start, after in [
        ("struct Fusion {", "static int bandMode; static V bandRate;\nstruct Fusion {"),
        (
            "*(1.f/32.f)+gyroOffset;",
            "*(1.f/32.f)+gyroOffset; if(bandMode==1)w=bandRate;",
        ),
        ("+.08*w.y;", "+.08*(bandMode==2?bandRate.y:w.y);"),
        ("+.08*w.x);", "+.08*(bandMode==2?bandRate.x:w.x));"),
    ]:
        require(src.count(start) == 1, "unexpected controller")
        src = src.replace(start, after)
    return src


def compile_replay(folder):
    code = read(ROOT / "yaw01/sketch/measured_seat_session.h", SESSION).decode()
    (folder / "session.h").write_text(
        instrument("\n".join(code.splitlines()[195:2833]))
    )
    exe = folder / "review"
    subprocess.run(
        [
            "clang++",
            "-std=c++17",
            "-DM2_OFFLINE_REPLAY",
            "-I",
            str(folder),
            "-Wall",
            "-Werror",
            "-O2",
            "-fsanitize=undefined",
            "-fno-sanitize-recover=all",
            str(Path(__file__).with_suffix(".cpp")),
            "-o",
            str(exe),
        ],
        check=True,
    )
    return exe


def compare(exe, rows, holds, hz, delay):
    require(hz in (None, 24.2), "unsupported replay cutoff")
    speeds = {}
    for trial in holds:
        hold = trial["hold"]
        start = hold[0]["seq"] - rows[0]["seq"]
        # Prefill from the last second of the rise. Never carry between trials.
        section = rows[start - 100 : start + len(hold) + 1]
        require(
            start >= 100 and all(r["enabled"] and not r["watchdog"] for r in section),
            "warmup",
        )
        gyro = np.array([r["imu_gyro_dps"] for r in section], dtype=np.float32) + BIAS
        smooth = filtered([r["imu_us"] for r in section], gyro, hz, delay)
        for r, v in zip(section, smooth, strict=True):
            speeds[r["seq"]] = v
    payload = []
    for r, n in zip(rows, rows[1:] + rows[-1:], strict=True):
        fields = sample(r).split()[:24]
        fields.extend([int(r["enabled"]), int(not r["enabled"] and n["enabled"])])
        fields.extend([int(r["seq"] in speeds), int(hz is not None), delay])
        fields.extend(map(float, speeds.get(r["seq"], (0, 0, 0))))
        payload.append(" ".join(map(str, fields)) + "\n")
    output = subprocess.check_output([exe], input="".join(payload), text=True)
    baseline = {}
    checks = {}
    axes = []
    for line in output.splitlines():
        kind, *data = line.split()
        if kind == "base":
            seq, quiet, active, *raw = map(int, data)
            next_row = rows[seq - rows[0]["seq"] + 1]
            require(
                active and raw == counts(next_row["targets"], 4095 / 360, 15),
                "target drift",
            )
            baseline[seq] = bool(quiet)
        elif kind == "axis":
            seq, axis, alternative = map(int, data)
            index = seq - rows[0]["seq"]
            require(
                seq in baseline and 0 <= axis < 15 and index + 2 < len(rows),
                "invalid axis",
            )
            previous, actual, following = [
                counts(rows[j]["targets"], 4095 / 360, 15)[axis]
                for j in (index, index + 1, index + 2)
            ]
            axes.append(
                {
                    "seq": seq,
                    "axis": axis,
                    "previous": previous,
                    "actual": actual,
                    "alternative": alternative,
                    "following": following,
                }
            )
        else:
            require(kind == "check", "branch")
            e = dict(zip(KEYS, map(int, data), strict=True))
            checks.setdefault((e["origin"], e["mode"]), []).append(e)
    require(
        baseline == {r["seq"]: r["quiet"] for trial in holds for r in trial["hold"]},
        "hold coverage",
    )
    for branch in checks.values():
        require(
            branch[-1]["end"] and branch[0]["seq"] == branch[0]["origin"],
            "missing branch",
        )
    for trial in holds:
        hold = trial["hold"]
        base = gate(hold)
        alt = gate(hold, np.array([speeds[r["seq"]] for r in hold]))
        starts = {r["seq"] for r in hold}
        events = [
            {
                "first": b[0],
                "last": b[-1],
                "quiet_diffs": sum(e["quiet"] != e["filtered"] for e in b),
            }
            for (seq, _), b in checks.items()
            if seq in starts
        ]
        require(sum(not e["first"]["reset"] for e in events) == 2, "entry")
        yield {
            "name": trial["name"],
            "first": hold[0]["seq"],
            "hz": hz,
            "delay": delay,
            "observed": base["first_uninterrupted_hit"],
            "projected": alt["first_uninterrupted_hit"],
            "axes": [a for a in axes if a["seq"] in starts],
            "frames": len(hold),
            "original_fast": len(base["fast"]),
            "hidden": sorted(set(base["fast"]) - set(alt["fast"])),
            "added": sorted(set(alt["fast"]) - set(base["fast"])),
            "events": events,
        }


def review():
    pins = {
        p.split(ROOT.name + "/", 1)[1]: h
        for h, p in (
            line.split(maxsplit=1)
            for line in read(ROOT / "evidence.sha256", INDEX).decode().splitlines()
        )
        if ROOT.name + "/" in p
    }
    holds = run(hold_inputs=True)
    with tempfile.TemporaryDirectory() as temp:
        exe = compile_replay(Path(temp))
        for name in NAMES:
            path = name + "/trace.json"
            rows = json.loads(read(ROOT / path, pins[path]))["rows"]
            trials = [t for t in holds if t["name"] == name]
            for hz, delay in [(None, 0), (None, 1), (24.2, 0), (24.2, 1)]:
                yield from compare(exe, rows, trials, hz, delay)


if __name__ == "__main__":
    print(json.dumps(list(review()), allow_nan=False, indent=2))
