"""Recheck paired DISARM recordings, replay only their timing through the offline gate."""

import csv
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

import m2_pair_cycle as cycle
import m2_tail_exit as tail
from m2_host_timing import require

MODES = ("poll", "ideal_timer", "fresh", "commit", "disarm", "rise", "link", "local")


def timing(events, frozen):
    indexed = tail.window_rows(frozen, events)
    require(len(indexed) == 64, "short diagnostic window")
    rows = []
    previous = None
    expired = 0
    first = 0
    for event, stored, stamp in zip(
        (r for r in events if r[0] == "tick" and 3000 <= int(r[2]) <= 3063),
        indexed,
        frozen["takes"],
        strict=True,
    ):
        take, tick, sample, check, size, seq, source, online, measured = map(
            int, event[1:]
        )
        require(
            tick == 3000 + len(rows)
            and online == measured == 1
            and (tick, stamp.take_us, check, seq, source) == stored
            and take == stamp.start_us
            and take <= stamp.take_us <= sample
            and size == int(bool(seq))
            and bool(seq) == bool(source)
            and 0 < take <= sample <= check
            and (not rows or rows[-1][2] < take),
            "tick identity",
        )
        if previous and check - previous[1] >= 75000:
            expired += 1
            first = first or tick
        if seq:
            require(0 < source <= sample and check - source < 75000, "incoming age")
            require(
                not previous or (seq == previous[0] + 1 and source > previous[1]),
                "intent order",
            )
            previous = (seq, source)
        rows.append((tick, sample, check, seq, source))
    require(
        previous and (not first or not rows[first - 3000][3]), "unexpected first trip"
    )
    return rows, first, expired


def windows(root):
    out = {}
    for summary in cycle.review_batch(root):
        suffix = summary["last_wait_us"] or summary["pair_policy"]
        key = f"{summary['batch']}/{summary['rotation']}-{suffix}/{summary['rate']}-{summary['case']}"
        folder = root / key
        raw = cycle.stream.capture_files(
            folder, json.loads((folder / "read.json").read_bytes())
        )
        frozen = tail.consume.decode(json.loads(raw["blocks.json"])[2])
        rows, first, count = timing(
            list(csv.reader(raw["mcu.csv"].decode().splitlines())), frozen
        )
        require(
            key not in out and count == summary["expired"], "different expiration count"
        )
        out[key] = (rows, first)
    require(len(out) == 88, "incomplete batch")
    return out


def verify(rows, first, index, line):
    mode, trip, at, age, receipt, prior, revoked, hard, later, blocked, commit = map(
        int, line.split()
    )
    require((mode, trip) == (index, first), "mismatched scenario")
    if trip:
        i = trip - 3000
        _, _, accepted, last, source = next(r for r in reversed(rows[:i]) if r[3])
        deadline = source + 75000
        require(rows[i - 1][2] < deadline <= rows[i][2], "wrong expiry")
        expected = deadline if mode in (1, 3, 4) else rows[i][2]
        require(
            (at, age, receipt, prior)
            == (expected, expected - source, expected - accepted, last),
            "changed trip evidence",
        )
        require(
            later == sum(bool(r[3]) for r in rows[i + 1 :]) > 0, "recovery coverage"
        )
        require(
            blocked == (mode == 2) and commit == (mode in (3, 4)), "wrong trip phase"
        )
    else:
        require(
            not any((at, age, receipt, prior, revoked, hard, later, blocked, commit)),
            "false trip",
        )
    return {
        "mode": MODES[index],
        "trip": trip,
        "at_us": at,
        "age_us": age,
        "receipt_us": receipt,
        "last_command": prior,
        "revoked": revoked,
        "hard": hard,
        "later": later,
        "blocked": blocked,
        "commit": commit,
        "hardware_clearance": False,
    }


def replay(exe, cases):
    inputs = []
    index = []
    for name, (rows, first) in cases.items():
        inputs.append(str(first))
        inputs.extend(" ".join(map(str, row)) for row in rows)
        index.extend((name, i) for i in range(len(MODES) if first else 2))
    proc = subprocess.run(
        [exe],
        input="\n".join(inputs) + "\n",
        stdout=subprocess.PIPE,
        text=True,
        check=True,
        timeout=30,
    )
    return [
        dict(path=name, **verify(*cases[name], i, line))
        for (name, i), line in zip(index, proc.stdout.splitlines(), strict=True)
    ]


if __name__ == "__main__":
    batch = windows(Path(sys.argv[1]))
    with tempfile.TemporaryDirectory() as tmp:
        gate = tail.compile_gate(
            Path(tmp),
            Path(os.environ["M2_SUPERVISOR_FW"]),
            Path(__file__).with_suffix(".cpp"),
        )
        results = replay(gate, batch)
    writer = csv.DictWriter(sys.stdout, fieldnames=list(results[0]))
    writer.writeheader()
    writer.writerows(results)
