"""Offline single-session packet order inference. Never grants clearance."""

import argparse
import csv
import json
import tempfile
from pathlib import Path
from typing import NamedTuple

import m2_ack_path as ack
import m2_last_pick as pick

require = pick.require
stream = pick.replay.stream


class Down(NamedTuple):
    entered: int
    begin: int
    end: int
    kind: int
    size: int


def pair(writes, received, wire):
    # Only for this isolated fixture: a single DISARM producer and no other
    # 98-byte method. No payloads exist in the pacer trace. Fail on coalescing,
    # holes, or reordering instead of looking for the nearest timestamp.
    commands = [r for r in wire if r.kind == 1 and r.size == 98]
    require(len(commands) == len(received) == len(writes) > 0, "command count")
    result = {}
    for (cmd, (sample, *_)), (rx, num, source, pending), frame in zip(
        writes.items(), received, commands, strict=True
    ):
        require((cmd, sample) == (num, source) and pending >= 0, "command order")
        require(frame.begin < (rx + 1) * 1000, "wire after receipt")
        result[cmd] = frame
    return result


def inspect_trace(verified):
    files = verified["files"]
    require("writes" in verified and "ack_path" in verified, "missing trace")
    pace = files["pace.log"]
    ((origin,),) = ack.records(pace, {"epoch"})["epoch"]
    ((_, zero),) = ack.records(files["mcu.csv.ack"], {"applied_count"})["applied_count"]
    delta = origin - zero
    ends = ack.records(pace, {"endbyte"})["endbyte"]
    reverse = [
        tuple(map(int, row[2:]))
        for row in csv.reader(pace.decode().splitlines())
        if row[:2] == ["wire", "to_cpp"] and row[6] in ("1", "2")
    ]
    # stream.review has already verified every frame against the Go log,
    # including sequence wrap, ACKs, writes, zero retries and final bytes.
    down = []
    for frame, (begin, end) in zip(reverse, ends, strict=True):
        require(frame[2] <= begin <= end == frame[3], "last byte")
        down.append(
            Down(frame[0] + delta, begin + delta, end + delta, frame[4], frame[8])
        )
    events = ack.records(files["mcu.csv"], {"rx", "try"})
    writes = verified["writes"]
    frames = pair(writes, events["rx"], down)
    upper = [(writes[k][2], -(-f.entered // 1000)) for k, f in frames.items()]
    queue = {row[1]: row for row in json.loads(files["queue.json"])}
    segments, _ = stream.pair_frames(pace.decode().splitlines())
    lower = []
    upstream = {}
    for raw in events["try"]:
        a = stream.Attempt(*raw)
        if a.channel or a.reason or a.seq not in queue:
            continue
        last = a.acknowledged + a.queued + (a.size - 1) // 256
        require(
            a.seq not in upstream and a.size == 262 and segments[last].size == 6,
            "upstream lineage",
        )
        # The final segment's first send begins before the complete
        # notification reaches Python. Its return could race Python.
        at = delta + segments[last].first_out
        lower.append((queue[a.seq][3], at // 1000))
        upstream[a.seq] = at
    require(set(queue) == set(upstream), "feedback coverage")
    return lower, upper, queue, upstream, frames, down


def ack_delay(router, index):
    # These times use only the Go process clock. No Go/MCU subtraction.
    go = ack.records(router, {"returned", "ack_pause"})
    ((pos, begin, end),) = go["ack_pause"]
    rows = go["returned"]
    require(
        0 <= pos <= index < len(rows) and rows[pos][5] <= begin <= end <= rows[pos][6],
        "pause order",
    )
    return {
        "frames_after_pause": index - pos,
        "paused_kind": rows[pos][0],
        "pause_ns": end - begin,
        "resume_to_write_ns": rows[index][6] - end,
    }


def classify(path, ppm):
    side = path[str(ppm)]["side"]
    if side["handler"] == "after":
        return {
            "after": "before_submit",
            "before": "queue",
            "unknown": "submit_uncertain",
        }[side["submit"]]
    if side["returned"] != "before":
        return "uncertain"
    if path["down_enter_ns"] >= 1000:
        return "before_pacer"
    if path["down_enter_ns"] < 0 and path["down_final_ns"][0] >= 1000:
        return "pacer"
    if path["down_final_ns"][1] < 0 and path["rx_us"] > 0:
        return "peer"
    return "uncertain"


def review(exe, folder):
    v = {}
    record = pick.review(exe, folder, inputs=v)
    lower, upper, q, up, frames, down = inspect_trace(v)
    if record["reason"] != 6:
        return record
    src, cmd, t = record["source"], record["command"], record["pick"]
    _, _, sample, submit, start, _ = q[src]
    require(sample == record["sample"], "feedback source")
    _, first, last, returned = v["writes"][cmd]
    frame = frames[cmd]
    record["path"] = {
        "queue_ns": start - submit,
        "handler_to_write_ns": first - start,
        "up_last_segment_start_ns": up[src] - t * 1000,
        "down_enter_ns": frame.entered - t * 1000,
        "down_final_ns": [frame.begin - t * 1000, frame.end - t * 1000],
        "rx_us": record["rx"] - t,
    }
    for ppm in (0, 10000, 50000):
        bounds = {}
        for key, h in (
            ("submit", submit),
            ("handler", start),
            ("first_write", first),
            ("returned", returned),
        ):
            lo, hi = pick.interval(h, lower, upper, ppm)
            a, b = record[str(ppm)]["bounds"][key]
            bounds[key] = [max(lo, a), min(hi, b)]
        record["path"][str(ppm)] = {
            "bounds": bounds,
            "side": {k: pick.locate(x, t) for k, x in bounds.items()},
        }
    if v["data"]["case"] == "ackwrite":
        record["path"]["ack"] = ack_delay(
            v["files"]["router.log"], next(i for i, x in enumerate(down) if x is frame)
        )
    record["path"]["stage"] = [
        classify(record["path"], ppm) for ppm in (0, 10000, 50000)
    ]
    return record


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folders", type=Path, nargs="+")
    with tempfile.TemporaryDirectory() as tmp:
        exe = Path(tmp) / "probe"
        pick.replay.build(exe)
        for folder in parser.parse_args().folders:
            print(json.dumps(review(exe, folder)), flush=True)
