"""Isolated one-frame duplicate IMU replay. No transport or motion API."""

import json
import subprocess
import tempfile
from collections import Counter
from pathlib import Path

from m2_settling import INDEX, NAMES, ROOT, counts, read, require, sample

PHASES = [
    "Idle",
    "Starting",
    "Capturing",
    "Align",
    "Transfer",
    "Rising",
    "Holding",
    "Descending",
    "Seated",
    "Releasing",
    "Settling",
    "Fault",
]


def replay(*, dwell=False, precision=False):
    pins = {
        p.split(ROOT.name + "/", 1)[1]: digest
        for digest, p in (
            line.split(maxsplit=1)
            for line in read(ROOT / "evidence.sha256", INDEX).decode().splitlines()
        )
        if ROOT.name + "/" in p
    }
    code = read(
        ROOT / "yaw01/sketch/measured_seat_session.h",
        "a9db9e1f7aecea0d9ed8df557f879a692ba79ab0dad4deed6b65d7b2a4344319",
    ).decode()
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        source = "\n".join(code.splitlines()[195:2833])
        if precision:
            from m2_balance_clock import instrument

            require(not dwell, "separate replay modes")
            source = instrument(source)
        (folder / "session.h").write_text(source)
        exe = folder / "replay"
        subprocess.run(
            [
                "clang++",
                "-std=c++17",
                "-DM2_OFFLINE_REPLAY",
                "-O2",
                *(["-DM2_CLOCK_REVIEW"] if precision else []),
                "-I",
                tmp,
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
            results = subprocess.check_output(
                [str(exe)] + (["dwell"] if dwell or precision else []),
                text=True,
                input=payload,
            ).splitlines()
            yield name, rows, results


def run():
    for name, rows, results in replay():
        for line, r in zip(results, (x for x in rows if x["enabled"]), strict=True):
            (
                seq,
                phase,
                base,
                alt,
                error,
                orig,
                dup,
                peak,
                age,
                fresh_age,
                q,
                q2,
                *goals,
            ) = map(int, line.split())
            require(
                seq == r["seq"]
                and not r["watchdog"]
                and r["posture_status"]
                == [263, 263, 257, 257, 257, 257, 258, 259, 260, 265, 265, 264][base],
                "baseline mismatch",
            )
            i = seq - rows[0]["seq"]
            require(
                i > 0 and rows[i] is r and rows[i - 1]["imu_us"] != r["imu_us"],
                "sequence",
            )
            delta = 0
            if orig:
                observed = counts(rows[i + 1]["targets"], 4095 / 360, 15)
                delta = max(abs(x - y) for x, y in zip(goals, observed, strict=True))
            yield (
                name,
                seq,
                PHASES[phase],
                base,
                alt,
                error,
                orig,
                dup,
                peak,
                age,
                fresh_age,
                q,
                q2,
                delta,
            )


def summarize(rows):
    results = {}
    for _, _, phase, base, alt, error, orig, dup, peak, age, _, q, q2, delta in rows:
        counts = results.setdefault(phase, Counter())
        counts["total"] += 1
        counts["baseline_diff"] += int(delta != 0)
        counts["both_diff"] += int(delta != 0 and peak != 0)
        counts["peak_baseline"] = max(counts["peak_baseline"], delta)
        counts["error_" + str(error)] += 1
        counts["changed_goal"] += int(peak > 0)
        counts["peak"] = max(counts["peak"], peak)
        counts["changed_phase"] += int(base != alt and not error)
        counts["changed_output_flag"] += int(orig != dup)
        counts["changed_quiet"] += int(q != q2)
        if dup:
            counts["min_slack"] = min(counts.get("min_slack", 20000), 20000 - age)
    return results


if __name__ == "__main__":
    print(json.dumps(summarize(run()), indent=2))
