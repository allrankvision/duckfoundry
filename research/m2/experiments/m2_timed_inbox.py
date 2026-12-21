"""Replay two independent checks against a pinned serialized guard history."""

import argparse
import json
import os
from pathlib import Path
import subprocess
import tempfile

import m2_output_timer as timer

require = timer.require
replay = timer.replay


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


def compare(serial, watch, first, rows):
    result, events = timer.schedule(serial, first, rows)
    history = {
        "tick": result[1],
        "reason": result[2],
        "stage": result[0],
        "confirmed": len(events),
        "hardware_clearance": False,
    }
    for mode in ("arrivals", "alarm"):
        data = subprocess.check_output(
            [watch, "--" + mode],
            text=True,
            input=replay.batch_input(first, rows),
            timeout=5,
        ).splitlines()
        stage, *numbers = data.pop().split()
        tick, when, edge, facts = map(int, numbers)
        require(
            data == [" ".join(map(str, e)) for e in events] and tick == result[1],
            "changed deadlines or stop tick",
        )
        require(events and edge == events[-1][2], "wrong active edge")
        if result[2] == 6:
            require(facts & 1 and when >= edge, "expiry missing")
            if mode == "alarm":
                require(stage == "alarm" and when == edge, "late observer")
            else:
                require(stage == result[0], "arrival recognition")
        elif result[2] == 9:
            require(
                facts & 2 and not facts & 1 and stage == "receive" and when < edge,
                "wrong overwrite",
            )
        else:
            require(
                result[2] == 0 and stage == "end" and not facts and not when,
                "unexpected result",
            )
        history[mode] = dict(stage=stage, when=when, edge=edge, facts=facts)
    return history


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folders", type=Path, nargs="+")
    with tempfile.TemporaryDirectory() as tmp:
        serial, watch = Path(tmp) / "serial", Path(tmp) / "watch"
        replay.build(serial)
        build(watch)
        for folder in parser.parse_args().folders:
            first, rows, _ = replay.batches(folder)
            print(
                json.dumps(
                    dict(folder=str(folder), **compare(serial, watch, first, rows))
                ),
                flush=True,
            )
