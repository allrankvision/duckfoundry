"""Offline launch/confirmation fault sweep on verified simulated DISARM data."""

import argparse
import json
import subprocess
import tempfile
from pathlib import Path

if __package__:
    from . import m2_output_timer as timer
else:
    import m2_output_timer as timer

replay = timer.replay


def sweep(exe, first, rows):
    result, events = timer.schedule(exe, first, rows)
    printed = subprocess.check_output(
        [exe, "--handoffs"],
        input=replay.batch_input(first, rows),
        text=True,
        timeout=10,
    )
    actual = [tuple(map(int, line.split())) for line in printed.splitlines()]
    expected = []
    committed = None
    for tick, check, due in events:
        # Before first grant previous idle take (or initial offer) is the
        # most recent finish. Thereafter the old sample remains binding.
        i = tick - 3000
        last = rows[i - 1][2] if i else first
        limit = min(
            due,
            committed if committed is not None else min(last + 20001, first + 75000),
        )
        replay.require(check < limit, "expired predecessor")
        expected.append((tick, check, limit, due, 17))
        committed = due
    replay.require(actual == expected, "different submission deadline or count")
    return result, actual


def review(exe, folder):
    first, rows, _ = replay.batches(folder)
    result, events = sweep(exe, first, rows)
    return {
        "folder": str(folder),
        "baseline": result,
        "events": events,
        "min_remaining_us": min(
            (limit - check for _, check, limit, _, _ in events), default=None
        ),
        "hardware_clearance": False,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folders", type=Path, nargs="+")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as td:
        exe = Path(td) / "guard"
        replay.build(exe)
        for folder in args.folders:
            print(json.dumps(review(exe, folder)))
