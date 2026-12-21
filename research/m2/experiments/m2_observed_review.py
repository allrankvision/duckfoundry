"""Compare page observations with independently recomputed offline handoff limits."""

import argparse
import json
import subprocess
import tempfile
from pathlib import Path

import m2_handoff_review as handoff

replay = handoff.replay


def sweep(exe, first, rows):
    result, baseline = handoff.sweep(exe, first, rows)
    output = subprocess.check_output(
        [exe, "--observed"],
        input=replay.batch_input(first, rows),
        text=True,
        timeout=15,
    )
    events = []
    for line, expected in zip(output.splitlines(), baseline, strict=True):
        tick, check, edge, due, accepted, expired, missing = map(int, line.split())
        replay.require((tick, check, edge, due) == expected[:4], "baseline drift")
        i = tick - 3000
        later = rows[i + 1][3] if i + 1 < len(rows) else edge
        times = {
            0: edge - 1,
            1: edge,
            2: edge + 1,
            3: check + 10000,
            4: check + 20000,
            8: later,
            9: later,
            14: edge,
            15: edge,
        }
        due_bits = sum(1 << k for k, t in times.items() if t >= edge)
        good_bits = sum(1 << k for k in [0, 3, 4, 9] if times[k] < edge)
        replay.require(
            (accepted, expired) == (good_bits, due_bits), "mismatched observation"
        )
        # Superseded before reading (7, 8) or while refreshing (17–19).
        lost = sum(1 << k for k in (7, 8, 17, 18, 19))
        replay.require(missing == lost & ~due_bits, "missed publication change")
        events.append([tick, check, edge, due, accepted, expired])
    return result, events


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folders", type=Path, nargs="+")
    parser.add_argument("--exe", type=Path)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as tmp:
        exe = args.exe or Path(tmp) / "watch"
        if not args.exe:
            replay.build(exe)
        for folder in args.folders:
            first, rows, _ = replay.batches(folder)
            result, events = sweep(exe, first, rows)
            print(
                json.dumps(
                    {
                        "folder": str(folder),
                        "baseline": result,
                        "events": events,
                        "hardware_clearance": False,
                    }
                ),
                flush=True,
            )
