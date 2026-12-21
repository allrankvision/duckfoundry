"""Compare the offline dual-task adapter against the original serialized guard."""

import argparse
import json
import os
from pathlib import Path
import subprocess
import tempfile

import m2_output_timer as timer

replay = timer.replay
require = timer.require


def build(exe):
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
            exe,
        ],
        check=True,
    )


def compare(serial, threaded, first, rows):
    result, events = timer.schedule(serial, first, rows)
    actual = subprocess.check_output(
        [threaded, "--deadlines"],
        text=True,
        input=replay.batch_input(first, rows),
        timeout=5,
    ).splitlines()
    require(
        actual == [" ".join(map(str, r)) for r in [*events, result]],
        "changed guard history",
    )
    inbox = subprocess.check_output(
        [threaded, "--inbox"],
        text=True,
        input=replay.batch_input(first, rows),
        timeout=5,
    ).splitlines()
    stage, *rest = inbox[-1].split()
    tick, reason, blocked, checks = map(int, rest)
    require(
        inbox[:-1] == actual[:-1]
        and (tick, blocked, checks) == (result[1], result[3], result[4])
        and (stage == result[0] or (stage == "sample" and result[0] == "receive")),
        "changed inbox deadlines, stop tick or suffix",
    )
    # Keep both observations. No rewriting an overflow to an expiry.
    # For the second receive, the serial guard checks the old basis
    # before detecting an occupied slot. The inbox cannot see that basis.
    overlap = None
    if reason != result[2]:
        require(
            stage == result[0] == "receive"
            and (result[2], reason) == (6, 9)
            and events
            and events[-1][0] == tick - 1,
            "unexpected stop mismatch",
        )
        batch = rows[tick - 3000][-1]
        due = events[-1][2]
        require(
            len(batch) >= 2
            and batch[0][0] < due <= batch[1][0]
            and timer.receive_stop(rows, tick, blocked) == batch[1],
            "overflow timing",
        )
        overlap = [batch[0][0], due, batch[1][0]]
    return dict(
        inbox_stage=stage,
        inbox_reason=reason,
        matched_stop=(reason == result[2] and stage == result[0]),
        arrival_deadline_arrival=overlap,
        stage=result[0],
        tick=result[1],
        reason=result[2],
        blocked=result[3],
        checks=result[4],
        confirmed=len(events),
        hardware_clearance=False,
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folders", type=Path, nargs="+")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as tmp:
        serial, threaded = Path(tmp) / "serial", Path(tmp) / "threaded"
        replay.build(serial)
        build(threaded)
        for folder in args.folders:
            first, rows, _ = replay.batches(folder)
            print(
                json.dumps(
                    {"folder": str(folder), **compare(serial, threaded, first, rows)}
                ),
                flush=True,
            )
