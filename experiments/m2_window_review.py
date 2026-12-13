"""Offline export of numeric timing observations from unloaded setup snapshots."""
import argparse
import json
from pathlib import Path
from statistics import median


def extract(packet):
    raw = packet["raw"]
    rows = packet["setup"]["events"]
    if (raw["enabled"] is not False or raw["arming"] is not False or
            raw["servo_alarms"] or raw["raw_mask"] != 32767 or not raw["imu_ok"]
            or raw["mcu_watchdog"] or not 0 <= raw["feedback_age_ms"] < 75
            or not 2 <= len(rows) <= 64):
        raise ValueError("Unverified torque-off status")
    last = rows[-1]
    if (raw["motors"] != packet["setup"]["motor_ids"] or len(set(raw["motors"])) != 15
            or raw["mcu_seq"] != last["seq"] or raw["bench_imu_us"] != last["imu_us"]
            or raw["mcu_command_seq"] != last["command_seq"] or raw["angles"] != last["angles"]):
        raise ValueError("Snapshot mismatch")
    duration = 0
    for i, row in enumerate(rows):
        if (row["kind"] != "feedback" or row["enabled"] is not False or row["mask"] != 32767
                or row["watchdog"] is not False or row["imu_ok"] is not True
                or row["servo_errors"] != [0]*15 or len(row["angles"]) != 15
                or row["epoch"] != last["epoch"]):
            raise ValueError("Invalid feedback")
        if i:
            dt = (row["sample_us"] - rows[i-1]["sample_us"]) % 2**32
            if not 0 < dt < 75000 or (row["seq"] - rows[i-1]["seq"]) % 2**32 != 1:
                raise ValueError("Discontinuous feedback")
            duration += dt
    if duration < 430000:
        raise ValueError("Short window")
    return dict(frames=len(rows), duration_us=duration, response_ms=float(packet["ms"]),
                bytes=int(packet["size"]), age_ms=round(raw["feedback_age_ms"], 3))


def export(folder):
    report = json.loads((folder / "summary.json").read_text())
    start, end = report["start"], report["end"]
    pair = report["pair"]
    counts = {k: int(end[k])-int(start[k]) for k in ("mcu_seq", "sequence_gaps", "loop_missed")}
    if min(counts.values()) < 0 or not counts["mcu_seq"]:
        raise ValueError("Counter reset or stale capture")
    windows = []
    previous = start["mcu_seq"] - 1
    for packet in map(json.loads, (folder / "windows.jsonl").read_text().splitlines()):
        seq = packet["raw"]["mcu_seq"]
        if not previous < seq <= end["mcu_seq"]:
            raise ValueError("Stale or out of range")
        previous = seq
        windows.append(extract(packet))
    return dict(delta=counts, windows=windows, cumulative={k: int(pair[k]) for k in
                ("version", "complete", "incomplete", "alarms", "mismatch")})


def summarize(run):
    rows = run["windows"]
    return (len(rows), median(r["response_ms"] for r in rows),
            max(r["age_ms"] for r in rows), run["delta"]["sequence_gaps"],
            run["delta"]["loop_missed"])


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("data", type=Path)
    cli.add_argument("--export", nargs=2, type=Path)
    args = cli.parse_args()
    if args.export:
        with args.data.open("x") as out:
            json.dump([export(p) for p in args.export], out, indent=2, allow_nan=False)
    for run in json.loads(args.data.read_text()):
        print(summarize(run))
