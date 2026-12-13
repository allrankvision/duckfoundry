"""Review delivery gaps independently of the MCU sequence and clock."""
import argparse
import json
from pathlib import Path


def timing(frames):
    k = [i for i,f in enumerate(frames) if f["enabled"] is True]
    if not k or k[-1]-k[0]+1 != len(k) or k[-1]+1 == len(frames):
        raise ValueError("Need a single powered span and an observed release")
    edge = k[-1]+1
    prev = frames[edge-1]
    elapsed = 0
    worst = None
    host_breaks = mcu_breaks = 0
    for i,f in enumerate(frames[edge:]):
        if f["enabled"] is not False or f["epoch"] != prev["epoch"]:
            raise ValueError("Interrupted release")
        dt = (f["sample_us"]-prev["sample_us"]) % 2**32
        if not 0 < dt < 2**31:
            raise ValueError("Invalid sample clock")
        if i:
            elapsed += dt
        gap = f["ns"]-prev["ns"]
        host_breaks += int(not 0 < gap < 75000000)
        step = (f["seq"]-prev["seq"]) % 2**32
        mcu_breaks += int(step != 1 or dt >= 75000)
        if worst is None or gap > worst["host_ns"]:
            worst = dict(host_ns=gap, sample_us=dt, seq_step=step,
                         start_relative_us=elapsed-dt)
        if elapsed >= 3000000:
            return dict(samples=i+1, elapsed_us=elapsed, host_breaks=host_breaks,
                        mcu_breaks=mcu_breaks, longest=worst)
        prev = f
    raise ValueError("Missing the end of the three-second window")


def summarize(report):
    return [(trial, r["host_breaks"], r["mcu_breaks"],
             round(r["longest"]["host_ns"]/1e6,3), r["longest"]["sample_us"]/1000)
            for trial,r in report.items()]


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("summary", type=Path)
    cli.add_argument("--export", nargs="+", type=Path)
    args = cli.parse_args()
    if args.export:
        results = {}
        for i,p in enumerate(args.export):
            frames = json.loads(p.read_text())["events"]
            results[str(i+1)] = timing([f for f in frames if f["kind"]=="feedback"])
        with args.summary.open("x") as out:
            json.dump(results,out,indent=2)
    print("index host_breaks mcu_breaks max_host_ms paired_mcu_ms")
    for row in summarize(json.loads(args.summary.read_text())):
        print(*row)
