"""Run host-only restart and output-boundary checks. No device or transport."""

import argparse
import csv
import json
import runpy
import subprocess
from hashlib import sha256
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory

from m2_output_guard import replace_once, variant, wire_recheck

HERE = Path(__file__).resolve().parent
RUNS = HERE.parent / "runs"
FIXTURE = RUNS / "m2-goal-p1stoproute-20261220/candidate"
HEADERS = {
    "entry": "8d50b5777747a590c7e2752e82f3c1c2bca913f16d99be9d839db5c7b71daf98",
    "cycle": "eb19fb84b4c918022c912e57bb4fe229c5a3159d979ef12c9188e39e62825429",
    "session": "caff0a4a778ea4fa785db8905fc19767eb304dec422c057c1bf648c10007cc78",
    "supervisor": "2980058c89d239f4cd106ac5aa36524c45d979c197e58895b5103d82020e1945",
    "gains": "c162137b7eb63f10766425ffca59893003004630da2cc52b951df9499f627a59",
    "runtime": "ba6bc335ad64cc9787a1ed89d90ad2480035663801c8bb198c130516891fd759",
}


def checked(path, fingerprint):
    data = path.read_bytes()
    if sha256(data).hexdigest() != fingerprint:
        raise ValueError(f"input changed: {path.name}")
    return data.decode()


def compile_test(source, fw, out, *, sanitize, extra=()):
    flags = ["-std=c++17", "-DM2_OFFLINE_REPLAY", "-MMD"]
    if sanitize:
        flags.extend(
            ["-O1", "-fsanitize=address,undefined", "-fno-sanitize-recover=all"]
        )
    else:
        flags.append("-O2")
    args = ["c++", *flags, "-I", out.parent, "-I", fw, *extra, source, "-o", out]
    subprocess.run(args, check=True)
    return out.with_suffix(".d").read_text().replace("\\\n", " ")


def result(exe, seed, mode=None):
    return subprocess.check_output(
        [exe] if mode is None else [exe, str(mode)], input=seed, text=True, timeout=10
    )


def check_wire(tmp, fw, dest, header, sanitize):
    raw = checked(
        FIXTURE / "test.cpp",
        "3b916d721e4228bfca53f49ee6da8375277cadfb7e042ccc99732f230667870b",
    )
    trace = checked(
        FIXTURE / "trace.csv",
        "54ce6397e6f5d73cddf3931338df2854a523b168ff638e0b3634325a167dbffc",
    )
    conditions = list(
        dict.fromkeys(row["case"] for row in csv.DictReader(StringIO(trace)))
    )
    assert len(conditions) == 26
    inputs = RUNS / "m2-adaptive-20261218/powered"
    seed = json.loads(
        checked(
            inputs / "initial.json",
            "805b7c6e81538703fef88541602e8042989c46d4e177f3c1fef5a4f56a1a1e6b",
        )
    )["end"]["setup"]["events"][-1]
    text = " ".join(
        map(
            str,
            [round(v * 16384 / 9.8) for v in seed["imu_acc_ms2"]]
            + [round(v * 32) for v in seed["imu_gyro_dps"]]
            + seed["angles"],
        )
    )
    extra = [
        "-I",
        inputs / "series07",
        "-I",
        RUNS / "m2-adaptive-20261217/mcu/observe01",
    ]
    for name, code, harness in [
        ("locks", header, raw),
        ("wire", *wire_recheck(header, raw)),
    ]:
        # Inject a second event after the final check too. This is a negative
        # control: the check alone can never make an external UART atomic.
        if name == "wire":
            point = "  if(Serial1.write("
            harness = replace_once(
                harness,
                point,
                """  if(active && goal)serialGap("past");
  if(enable && mode.find("pastarm_")==0){
    active=true;start=t;snapshot("arm_window");serialGap("pastarm");
  }
"""
                + point,
            )
            conditions.extend(
                ["past_stop", "past_delay", "pastarm_stop", "pastarm_delay"]
            )
        folder = tmp / name
        folder.mkdir()
        source = folder / "test.cpp"
        source.write_text(harness)
        local = folder / "m2_local_bus.h"
        local.write_text(code)
        deps = compile_test(source, fw, folder / name, sanitize=sanitize, extra=extra)
        assert [Path(f) for f in deps.split() if f.endswith("/m2_local_bus.h")] == [
            local
        ]
        output = trace.splitlines()[0] + "\n"
        for mode in conditions:
            log = result(folder / name, text, mode)
            output += log
            rows = list(csv.DictReader(StringIO(trace.splitlines()[0] + "\n" + log)))
            assert all(r["case"] == mode for r in rows)
            r = rows[-1]
            called = int(r["goal_calls"])
            enable = any(v["event"] == "enable_write" for v in rows)
            if mode in (
                "motor",
                "cmd1",
                "cmd2",
                "queued",
                "queued_late",
                "late",
                "age20001",
            ):
                assert called == 0 and int(r["off_calls"]) > 0, mode
            if mode in ("control", "age20000"):
                assert called == 1 and r["reason"] == "0", mode
            if mode in ("before_stop", "before_delay"):
                assert called == int(name == "locks") and r["mock_on"] == "0", mode
            if mode in ("arm_stop", "arm_delay"):
                assert enable == (name == "locks") and r["mock_on"] == "0", mode
            if mode.startswith(("inside_", "flush_", "past_")):
                assert called == 1, mode
            if mode.startswith("pastarm_"):
                assert enable and r["mock_on"] == "0", mode
            if mode.endswith("_stall") or mode == "gate_wait":
                assert r["off_calls"] == "0" and r["event"] == "still_paused", mode
        if name == "locks":
            assert output == trace
        (dest / (name + ".csv")).write_text(output)


def run(controller, dest, *, sanitize=False, wire=False):
    if not __debug__:
        raise RuntimeError("assertions required")
    fw = controller / "firmware"
    for name, fingerprint in HEADERS.items():
        checked(fw / f"m2_local_{name}.h", fingerprint)
    checked(
        fw / "m2_exit_policy.h",
        "b5a07e2f0aca835112b92038e4a656dcb717db1af52a5f9752e71146e44901a9",
    )
    generator = checked(
        controller / "verify_m2_offline.py",
        "f9c04ea7b60b348112d030be4d1ade3528a3f5a8d4708621c37c9176ec8fd684",
    )
    # Use the pinned flat-foot fixture, without importing any live controller.
    dest.mkdir(parents=True, exist_ok=False)
    with TemporaryDirectory() as work:
        tmp = Path(work)
        fixture = tmp / "fixtures.py"
        fixture.write_text(generator)
        seed = runpy.run_path(str(fixture))["fixtures"](tmp, flat=True)
        compile_test(
            HERE / "m2_restart_replay.cpp",
            fw,
            tmp / "restart",
            sanitize=sanitize,
            extra=["-Wall", "-Werror"],
        )
        (dest / "restart.csv").write_text(result(tmp / "restart", seed))
        header = variant(fw / "m2_local_bus.h")
        # Original non-UART controller tests exercise setup, power, rollback
        # and eight injected faults without the artificial pre-write pause.
        bench = checked(
            controller / "verify_m2_bus.cpp",
            "71454ee73a5549071ef403a1d422814aa33303438a479b50bd0194c3c5ff64ea",
        )
        bench = replace_once(
            bench,
            "void k_mutex_lock(int*,int){}",
            "constexpr int K_NO_WAIT=1; int k_mutex_lock(int*,int){return 0;}",
        )
        (tmp / "bench.cpp").write_text(bench)
        logs = []
        for kind, code in [
            ("baseline", (fw / "m2_local_bus.h").read_text()),
            ("new", header),
        ]:
            (tmp / "m2_local_bus.h").write_text(code)
            compile_test(tmp / "bench.cpp", fw, tmp / kind, sanitize=sanitize)
            logs.append("".join(result(tmp / kind, seed, i) for i in range(9)))
        assert logs[0] == logs[1]
        (dest / "regression.log").write_text(logs[0])
        if wire:
            check_wire(tmp, fw, dest, header, sanitize)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "controller", type=Path, help="Controller experiments directory"
    )
    parser.add_argument("output", type=Path)
    parser.add_argument("--sanitize", action="store_true")
    parser.add_argument(
        "--wire", action="store_true", help="Also require local stop-route archive"
    )
    args = parser.parse_args()
    run(args.controller.resolve(), args.output, sanitize=args.sanitize, wire=args.wire)
