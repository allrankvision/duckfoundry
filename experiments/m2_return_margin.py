"""Offline return01 full-session replay. Run at the controller worktree root.

The two clocks and on-edge come from the recording. Per-frame task runtimes
were not recorded. Output comparison uses the next feedback row. All data
following a command divergence remain observations of the original firmware.
"""

import hashlib
import json
import subprocess
import tempfile
from pathlib import Path

ROOT = Path.cwd()
SRC = ROOT / "experiments"
FW = SRC / "firmware"
P = ROOT / "runs/m2-adaptive-20261218/powered"
HISTORY = P / "return01"
SKILL = ROOT / "runs/m2-adaptive-20261217/mcu/observe01/m2_local_skill.h"
DATA = HISTORY / "m2_local_data.h"
HEADER = HISTORY / "sketch/measured_seat_session.h"
DRIVER = SRC / "verify_m2_return_margin.cpp"
TRACE = HISTORY / "trace.json"
MONITOR = HISTORY / "live.json"


def require(ok, message):
    if not ok:
        raise ValueError(message)


def ticks(values, scale):
    result = [round(x * scale) for x in values]
    require(
        all(abs(x * scale - y) < 0.001 for x, y in zip(values, result, strict=True)),
        "units",
    )
    return result


def input_stream(rows, words):
    lines = []
    for seq in range(words[1], words[16] + words[7] + 1):
        r = rows[seq]
        require(
            r["mask"] == 32767
            and r["imu_ok"]
            and not r["watchdog"]
            and not any(r["servo_errors"]),
            "invalid feedback",
        )
        require(r["enabled"] == (seq > words[16]), "unexpected torque edge")
        if lines:
            require(0 < r["sample_us"] - rows[seq - 1]["sample_us"] <= 20000, "clock")
        require(0 <= r["sample_us"] - r["imu_us"] <= 20000, "stale IMU")
        # Request stand at the recorded capture edge, keep through capture,
        # request lowering after the original first holding decision.
        stand = words[16] <= seq and rows[seq - 1]["posture_status"] != 258
        lower = rows[seq - 1]["posture_status"] == 258
        values = [
            seq,
            r["sample_us"],
            r["imu_us"],
            int(r["enabled"]),
            int(stand),
            int(lower),
            *ticks(r["imu_acc_ms2"], 16384 / 9.8),
            *ticks(r["imu_gyro_dps"], 32),
            *r["angles"],
            *r["fused_gravity"],
            *r["gyro_corrected"],
        ]
        require(len(values) == 33, "shape")
        lines.append(" ".join(map(str, values)))
    return ("\n".join(lines) + "\n").encode()


def build(tmp, old, host):
    exe = tmp / f"test-{int(old)}-{int(host)}"
    args = [
        "c++",
        "-std=c++17",
        "-O2",
        "-Wall",
        "-Werror",
        "-ffp-contract=off",
        "-I" + str(tmp),
        "-I" + str(FW),
        "-I" + str(DATA.parent),
        "-I" + str(SKILL.parent),
    ]
    if old:
        args.append("-DORIGINAL_RETURN01")
    if host:
        args.append("-DM2_ARCHIVE_FUSION")
    subprocess.run([*args, DRIVER, "-o", exe], check=True)
    return exe


def replay(exe, stream, delays):
    output = subprocess.check_output([exe, *map(str, delays)], input=stream)
    data = {}
    for line in output.decode().splitlines():
        fields = line.split()
        seq, phase, error = map(int, fields[:3])
        require(len(fields) in (8, 23), "output")
        data[seq] = {
            "phase": phase,
            "error": error,
            "tilt": float(fields[3]),
            "limit": float(fields[4]),
            "checks": int(fields[5]),
            "skip": int(fields[6]),
            "origin": int(fields[7]),
            "goal": list(map(int, fields[8:])),
        }
    return data


def analyze(rows, words, data, old, baseline):
    seq = max(data)
    stop = data[seq]
    require(stop["origin"] and stop["checks"] == words[21], "capture or flat checks")
    first_hold = next(i for i, r in rows.items() if r["posture_status"] == 258)
    fault = next(i for i, r in rows.items() if r["posture_status"] == 264)
    # The supervisor owns the initial enable goal. Session emits references
    # from the first powered sample through the tick before a hard trip.
    expected = range(words[16] + 1, seq if old else seq + 1)
    require(
        [i for i, r in data.items() if r["goal"]] == list(expected), "goal coverage"
    )
    diff = {}
    for i in expected:
        target = ticks(rows[i + 1]["targets"], 4095 / 360)
        d = [a - b for a, b in zip(data[i]["goal"], target, strict=True)]
        if any(d):
            diff[i] = d
    first = min(diff) if diff else None

    def dt(a, b):
        return rows[a]["sample_us"] - rows[b]["sample_us"]

    def margin(i):
        return round(data[i]["limit"] - data[i]["tilt"], 6)

    base = {
        "start_seq": min(data),
        "origin_seq": next(i for i in rows if rows[i]["sample_us"] == stop["origin"]),
        "final_seq": seq,
        "phase": stop["phase"],
        "error": stop["error"],
        "limit_deg": stop["limit"],
        "tilt_deg": stop["tilt"],
        "hard_margin_deg": margin(seq),
        "compared_commands": len(expected),
        "changed_commands": len(diff),
        "first_record_diff_seq": first,
        "last_record_diff_seq": max(diff, default=None),
        "max_diff_ticks": max((abs(x) for d in diff.values() for x in d), default=0),
    }
    if old:
        base.update(
            recorded_fault_seq=fault,
            recorded_hold_seq=first_hold,
            replay_hold_seq=next((i for i, r in data.items() if r["phase"] == 6), None),
        )
        return base
    require(stop["phase"] == 7 and not stop["error"] and first is not None, "no return")
    first = next(i for i in expected if data[i]["goal"] != baseline[i]["goal"])
    require(first < seq and first > min(expected), "unmatched baseline")
    require(
        all(
            baseline[i]["goal"] == ticks(rows[i + 1]["targets"], 4095 / 360)
            for i in range(first - 1, seq + 1)
        ),
        "original did not match near transition",
    )
    join_step = [
        a - b for a, b in zip(stop["goal"], data[seq - 1]["goal"], strict=True)
    ]
    # Sensitivity only: scan the recorded old path with a hypothetical
    # constant error on (limit minus tilt); do not change the controller.
    eligible = next(
        i
        for i in baseline
        if rows[i]["sample_us"] >= rows[first_hold]["sample_us"] - 1000000
    )
    offsets = {}
    for md in (-10, -2, 0, 2, 10):
        crossed = next(
            (
                i
                for i in range(eligible, max(baseline) + 1)
                if baseline[i]["limit"] - baseline[i]["tilt"] + md / 1000 <= 1.2
            ),
            None,
        )
        offsets[str(md)] = crossed
    require(None not in offsets.values(), "missing sensitivity crossing")
    require(offsets["0"] == seq, "margin and transition disagree")
    require(max(map(abs, join_step)) <= 4, "transition exceeds one-tick slew allowance")
    base.update(
        reference_window=[
            {
                "seq": i,
                "limit_deg": baseline[i]["limit"],
                "tilt_deg": baseline[i]["tilt"],
                "distance_to_soft_deg": round(
                    baseline[i]["limit"] - baseline[i]["tilt"] - 1.2, 8
                ),
            }
            for i in range(min(offsets.values()) - 1, max(offsets.values()) + 1)
        ],
        first_candidate_vs_original_seq=first,
        first_candidate_vs_original_ticks=diff[first],
        counterfactual_span_us=dt(seq, first),
        margin_bias_millideg_to_crossing_seq=offsets,
        before_recorded_hold_us=dt(first_hold, seq),
        before_recorded_fault_us=dt(fault, seq),
        before_recorded_off_us=dt(fault + 1, seq),
        skip_reference_steps=stop["skip"],
        previous_margin_deg=margin(seq - 1),
        join_step_ticks=join_step,
        imu_age_us=rows[seq]["sample_us"] - rows[seq]["imu_us"],
        imu_interval_us=rows[seq]["imu_us"] - rows[seq - 1]["imu_us"],
    )
    return base


def main():
    source = json.loads(TRACE.read_bytes())["rows"]
    rows = {r["seq"]: r for r in source}
    require(
        len(rows) == len(source)
        and list(rows) == list(range(min(rows), max(rows) + 1)),
        "sequence",
    )
    words = json.loads(MONITOR.read_bytes())["words"]
    require(words[4] == 20 and words[6] == 1 and words[19] == 0, "unexpected run")
    stream = input_stream(rows, words)
    archived = HEADER.read_text()
    start = archived.index("namespace m2local {")
    end = archived.index(
        "} // namespace m2local", archived.index("struct Session {")
    ) + len("} // namespace m2local")
    for path in (SKILL, DATA):
        require(path.read_text().strip() in archived, "unmatched " + path.name)
    results = {}
    originals = {}
    with tempfile.TemporaryDirectory() as name:
        tmp = Path(name)
        (tmp / "archived_session.h").write_text(archived[start:end] + "\n")
        for old in (True, False):
            for host in (False, True):
                exe = build(tmp, old, host)
                key = ("original" if old else "candidate") + (
                    "_host" if host else "_imu"
                )
                run = replay(exe, stream, (500, 1000))
                if old:
                    originals[host] = run
                result = analyze(rows, words, run, old, originals[host])
                result["delay_sweep_same"] = all(
                    analyze(rows, words, replay(exe, stream, d), old, originals[host])
                    == result
                    for d in [(0, 0), (1000, 2873), (2000, 3000)]
                )
                results[key] = result
    require(
        results["original_imu"]["final_seq"]
        == results["original_imu"]["recorded_fault_seq"]
        and results["original_imu"]["error"] == words[4],
        "fault not reproduced",
    )
    require(all(r["delay_sweep_same"] for r in results.values()), "timing sensitivity")
    files = [
        TRACE,
        MONITOR,
        HEADER,
        SKILL,
        DATA,
        DRIVER,
        Path(__file__).absolute(),
        *(FW / f"m2_local_{name}.h" for name in ("session", "cycle", "entry")),
    ]
    print(
        json.dumps(
            {
                "results": results,
                "sha256": {
                    str(p.relative_to(ROOT)): hashlib.sha256(p.read_bytes()).hexdigest()
                    for p in files
                },
            },
            indent=2,
            allow_nan=False,
        )
    )


if __name__ == "__main__":
    main()
