"""Counterfactual only. Feed timestamps into a synthetic, already standing RAM session."""

import csv
import json
import os
import subprocess
import tempfile
from pathlib import Path

from m2_restore_audit import require, tree
from m2_tick_replay import timing

RUNS = Path(__file__).resolve().parents[1] / "runs"
BASE = RUNS / "m2-controller-20261218-link-charged/base/sketch"
MASK = (1 << 32) - 1


def build(path):
    tree(BASE, "194e0b1976080e3f29cd53ec7d6b0e9f45f872cb6ea57a58ccf82109038dddfb")
    subprocess.run(
        [
            os.getenv("CXX", "c++"),
            "-std=c++17",
            "-O2",
            "-DM2_OFFLINE_REPLAY",
            "-I",
            str(BASE),
            str(Path(__file__).with_suffix(".cpp")),
            "-o",
            str(path),
        ],
        check=True,
    )


def replay(exe, first, rows):
    require(0 <= first <= MASK and rows, "missing sample")
    lines = []
    for guarded in (0, 1):
        lines.append(f"{first} {len(rows)} {guarded}")
        last = first
        for now, got, src in rows:
            require(
                0 < (now - last) & MASK < 2**31 and got in (0, 1) and (got or not src),
                "bad row",
            )
            lines.append(f"{now & MASK} {got} {src & MASK}")
            last = now
    out = subprocess.check_output([str(exe)], input="\n".join(lines) + "\n", text=True)
    return [list(map(int, line.split())) for line in out.splitlines()]


def synthetic(exe):
    for first in (20000000, MASK - 40000):
        for age in (74999, 75000, 75001, 80000):
            for renew in (0, 1):
                rows = [(first + t, 0, 0) for t in range(10000, 70001, 10000)]
                rows.append((first + age, renew, first + 60000 if renew else 0))
                old, new = replay(exe, first, rows)
                require(
                    bool(old[0]) == (age >= 75000 and not renew)
                    and bool(new[0]) == (age >= 75000),
                    "boundary",
                )
                yield [first, age, renew, old, new]


def archive(exe):
    for batch, name in (("cpu", "all"), ("load", "full"), ("load", "motion")):
        root = RUNS / f"m2-goal-p0{batch}-20261220"
        with (root / (name + ".csv")).open() as f:
            for entry in csv.DictReader(f):
                folder = root / entry["trial"]
                first, ticks = timing(folder)
                rows = [
                    (start, int(bool(cmd)), source)
                    for start, _, _, _, _, cmd, _, source in ticks
                ]
                old, new = replay(exe, first, rows)
                yield [str(folder.relative_to(RUNS)), old, new]


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as d:
        exe = Path(d) / "check"
        build(exe)
        print(
            json.dumps(
                {"boundary": list(synthetic(exe)), "windows": list(archive(exe))}
            )
        )
