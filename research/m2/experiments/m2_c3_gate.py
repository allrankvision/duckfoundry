"""Use only C3 timing in the existing offline exit replay. No device path."""

import json
import os
import sys
import tempfile
from pathlib import Path

import m2_c3_take as peer
import m2_pair_exit as gate
from m2_luwu_concurrent import check


def cases(trial):
    """Independent 64-tick windows. No recovery or new authority in a window."""
    ticks = trial["ticks"]
    origin = ticks[0][1]
    at = {seq: 1 + (stamp - origin) // 1000 for seq, stamp, _ in ticks}
    changes = {r["tick"]: r for r in trial["rows"] if r["tick"] is not None}
    for index, label in peer.stream.FAULTS.items():
        start = index - 22
        window = ticks[start : start + 64]
        check(len(window) == 64, "truncated guard replay")
        last = first = 0
        rows = []
        for i, (seq, _, _) in enumerate(window, 3000):
            now = at[seq]
            row = changes.get(seq)
            command = source = 0
            if last and now - last >= 75000 and not first:
                first = i
                check(row is None, "unexpected simultaneous refresh")
            if row:
                source = at[row["source"]]
                command = row["number"]
                check(
                    0 < source < now and (first or now - source < 75000),
                    "invalid source",
                )
                last = source
            rows.append((i, now, now, command, source))
        check(last, "empty replay")
        faults = sorted(set(trial["sweep"][0]["old"] + trial["sweep"][0]["new"]))
        # The first few ticks can be the tail of the preceding fault. Only
        # compare from the first fresh command that can open this window.
        begin = next(i for i, r in enumerate(rows) if r[3])
        expected = next(
            (seq for seq in faults if window[begin][0] < seq <= window[-1][0]), None
        )
        check(
            (window[first - 3000][0] if first else None) == expected,
            "expiry disagreement",
        )
        yield label, (rows, first)


def replay(root, fw):
    windows = {}
    for arm, group in peer.batch(root).items():
        for i, trial in enumerate(group["runs"]):
            for label, case in cases(trial):
                windows[f"{arm}/{i}/{label}"] = case
    with tempfile.TemporaryDirectory() as tmp:
        exe = gate.tail.compile_gate(
            Path(tmp), fw, Path(gate.__file__).with_suffix(".cpp")
        )
        return gate.replay(exe, windows)


if __name__ == "__main__":
    print(
        json.dumps(
            replay(Path(sys.argv[1]), Path(os.environ["M2_SUPERVISOR_FW"])),
            sort_keys=True,
        )
    )
