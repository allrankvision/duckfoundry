"""Run the three offline J2 checks in fresh processes with separate logs."""

import argparse
import json
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
TESTS = [
    "test_m2_startup_query",
    "test_m2_terminal_boot",
    "test_m2_link_observe",
    "test_m2_stop_lifecycle",
    "test_m2_readout",
    "test_m2_cycle_budget",
    "test_m2_first_budget",
    "test_m2_rx_cycle",
    "test_m2_rx_join",
    "test_m2_capture",
    "test_m2_router_pair",
    "test_m2_router_timing",
    "test_m2_bundle_rehearsal",
    "test_m2_restore_audit",
    "test_m2_refusal_preflight",
    "test_m2_stock_match",
    "test_m2_pages",
    "test_m2_tick_reader",
    "test_m2_tick_replay",
    "test_m2_refusal_stage",
    "test_m2_router_inventory",
    "test_m2_router_session",
]


def run(output, name, args):
    start = time.monotonic()
    with (
        (output / (name + ".log")).open("xb") as stdout,
        (output / (name + ".err")).open("xb") as stderr,
    ):
        code = subprocess.run(
            [sys.executable, "-B", *args], check=False, stdout=stdout, stderr=stderr
        ).returncode
    return {"exit": code, "seconds": round(time.monotonic() - start, 2)}


def reconcile(output):
    def report(name):
        raw = (output / (name + ".log")).read_text()
        return json.loads(raw[raw.index("{") :])

    bundle, owner = report("bundle"), report("owner")
    source = bundle["expected_mcu_source"]
    if not source or any(
        owner["cases"][case]["review"]["source"] != source
        for case in ("normal", "loss")
    ):
        raise ValueError("inconsistent MCU source")
    return source


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ("trial", "candidate", "binding", "base", "archive", "output"):
        parser.add_argument(key, type=Path)
    parser.add_argument("--jobs", type=int, choices=(1, 2, 3), default=3)
    args = parser.parse_args()
    output = args.output
    output.mkdir(parents=True, exist_ok=False)
    common = [args.trial, args.candidate, args.binding, args.base]
    commands = {
        "tests": ["-m", "unittest", *TESTS],
        "bundle": [
            HERE / "m2_bundle_rehearsal.py",
            *common,
            "--stock-archive",
            args.archive,
            "--segments",
            "--with-first",
        ],
        "owner": [
            HERE / "verify_m2_packed_owner.py",
            *common,
            args.archive,
            output / "owner",
        ],
    }
    start = time.monotonic()
    with ThreadPoolExecutor(max_workers=args.jobs) as pool:
        tasks = {k: pool.submit(run, output, k, v) for k, v in commands.items()}
        results = {k: task.result() for k, task in tasks.items()}
    summary = {
        "jobs": args.jobs,
        "checks": results,
        "hardware_clearance": False,
        "seconds": round(time.monotonic() - start, 2),
        "passed": False,
    }
    if all(r["exit"] == 0 for r in results.values()):
        try:
            summary["source"] = reconcile(output)
            summary["passed"] = True
        except (KeyError, TypeError, ValueError, OSError) as exc:
            summary["error"] = str(exc)
    encoded = json.dumps(summary, indent=2)
    (output / "summary.json").write_text(encoded + "\n")
    print(encoded)
    return 0 if summary["passed"] else 1


if __name__ == "__main__":
    sys.exit(main())
