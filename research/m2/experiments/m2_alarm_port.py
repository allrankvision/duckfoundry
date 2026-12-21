"""Host UART surrogate and periodic wake audit. No physical I/O."""

import argparse
import json
import os
import subprocess
import tempfile
from pathlib import Path

import m2_timed_inbox as timed
import m2_tx_trip as trip

require = timed.require


def build(folder, sanitizer=None):
    src = trip.source(True)
    before = "  if(Serial1.write("
    after = "      if(busShort!=initialWrites || !session.timely(micros()) || pendingStop())trip(57);"
    require(src.count(before) == src.count(after) == 1, "different output path")
    src = src.replace(
        before, "  if(fun==0x83 && !checkGoal()){veto=true;return;}\n" + before
    )
    src = src.replace(
        after,
        "      if(veto || (edge->load()&Word::Stop))trip(68);\n      else "
        + after.strip(),
    )
    flush = "  Serial1.flush();++writes;"
    require(src.count(flush) == 1, "goal flush")
    src = src.replace(flush, "  if(veto)return;\n" + flush)
    (folder / "pinned_trip.h").write_text(src)
    exe = folder / "port"
    flags = (
        [f"-fsanitize={sanitizer}", "-fno-sanitize-recover=all"] if sanitizer else []
    )
    subprocess.run(
        [
            os.getenv("CXX", "c++"),
            "-std=c++17",
            "-DM2_OFFLINE_REPLAY",
            "-O2",
            "-pthread",
            *flags,
            "-I",
            folder,
            Path(__file__).with_suffix(".cpp"),
            "-o",
            exe,
        ],
        check=True,
    )
    return exe


def spans(serial, watch, folder):
    first, rows, _ = timed.replay.batches(folder)
    result, events = timed.timer.schedule(serial, first, rows)
    lines = subprocess.check_output(
        [watch, "--launch"],
        text=True,
        input=timed.replay.batch_input(first, rows),
        timeout=5,
    ).splitlines()
    final = lines.pop().split()
    require(int(final[1]) == result[1], "stop tick")
    previous = first
    prior = first
    due = None
    out = []
    for line, event in zip(lines, events, strict=True):
        limit, tick, check, expires = map(int, line.split())
        require((tick, check, expires) == event, "changed completion")
        i = tick - 3000
        sample = rows[i][2]
        if not out and i:
            previous = rows[i - 1][2]
        packets = rows[i][-1]
        source = prior
        if packets:
            frame = packets[-1][2]
            source = first if frame == 2999 else rows[frame - 3000][2]
        expected = min(previous + 20001, sample + 20001, prior + 75000, source + 75000)
        if due is not None:
            expected = min(expected, due)
        require(check < limit == expected, "handoff edge")
        out.append(limit - check)
        previous, prior, due = check, source, expires
    return out


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folders", type=Path, nargs="+")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        exe = build(root)
        serial, watch = root / "serial", root / "watch"
        timed.replay.build(serial)
        timed.build(watch)
        for folder in args.folders:
            values = spans(serial, watch, folder)
            rows = subprocess.check_output(
                [exe], text=True, input=" ".join(map(str, values)), timeout=5
            ).splitlines()
            require(rows == [f"{n} 99" for n in values], "phase coverage")
            print(
                json.dumps(dict(folder=str(folder), spans=values, device_tested=False)),
                flush=True,
            )
