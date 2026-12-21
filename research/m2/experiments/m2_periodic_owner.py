"""Synthetic 100 us callback sweep over verified short DISARM replay windows."""

import argparse
import csv
import os
import subprocess
import sys
import tempfile
from pathlib import Path

if __package__:
    from . import m2_owner_window as owner
else:
    import m2_owner_window as owner

require = owner.require


def build(path):
    subprocess.run(
        [
            os.getenv("CXX", "c++"),
            "-std=c++17",
            "-O2",
            "-pthread",
            "-Wall",
            "-Wextra",
            "-Werror",
            "-DM2_OFFLINE_REPLAY",
            str(Path(__file__).with_suffix(".cpp")),
            "-o",
            path,
        ],
        check=True,
    )


def sweep(exe, first, rows, due, detected):
    require(first < due <= detected, "bad expiry")
    raw = subprocess.check_output(
        [exe],
        text=True,
        timeout=10,
        input=f"{due} " + owner.timer.replay.batch_input(first, rows),
    )
    records = iter(raw.splitlines())
    for gap in (0, 4000, 5000, 6000):
        hits = 0
        lags = []
        for phase in range(100):
            line = next(records, "")
            values = list(map(int, line.split()))
            wake = gap + (first + phase - due - gap) % 100
            lag = min(wake, detected - due)
            callback = int(wake == lag)
            require(
                len(values) == 7
                and values[:6] == [gap, phase, callback, lag, wake, 1]
                and values[-1]
                == sum(m[0] >= due + lag for *_, batch in rows for m in batch),
                "periodic trace mismatch",
            )
            hits += callback
            lags.append(lag)
        yield {
            "gap_us": gap,
            "timer_first": hits,
            "control_first": 100 - hits,
            "min_us": min(lags),
            "max_us": max(lags),
            "hardware_clearance": False,
        }
    require(next(records, None) is None, "extra phase")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folders", nargs="+", type=Path)
    results = []
    with tempfile.TemporaryDirectory() as tmp:
        serial, periodic = Path(tmp) / "serial", Path(tmp) / "periodic"
        owner.timer.replay.build(serial)
        build(periodic)
        for folder in parser.parse_args().folders:
            expiry = {}
            result = owner.review(serial, folder, expiry=expiry)
            if expiry:
                require(result["phase"] == "sample", "expected sample expiry")
                results.extend(
                    {"trial": str(folder), **r} for r in sweep(periodic, **expiry)
                )
    require(results, "no expiry windows")
    writer = csv.DictWriter(sys.stdout, fieldnames=list(results[0]))
    writer.writeheader()
    writer.writerows(results)
