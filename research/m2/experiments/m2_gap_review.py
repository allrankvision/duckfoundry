"""Verify native retrospective windows. Timing evidence only, never acceptance."""

import argparse
import csv
import io
import json
import re
from collections import defaultdict
from pathlib import Path

if __package__:
    from . import m2_gap_trace as gap
    from . import m2_stream_review as stream
else:
    import m2_gap_trace as gap
    import m2_stream_review as stream

require = stream.require
ENQUEUE, POLL, WRITE, FRAME, RECEIVE = range(1, 6)


def hits(raw, last):
    """Derive every trigger from actual submissions, including the control."""
    queue = json.loads(raw)
    prior = None
    found = {}
    for q in queue:
        method, seq, sample, submitted, started, ok = q
        require(
            method == "duck_state"
            and ok is True
            and all(type(x) is int for x in q[1:5])
            and 3000 <= seq <= last
            and 0 < submitted <= started
            and sample > 0,
            "queue entry",
        )
        if prior:
            require(
                prior[1] < seq and prior[2] < sample and prior[3] <= submitted,
                "submission order",
            )
            if (
                seq == 3008
                or seq != prior[1] + 1
                or submitted - prior[3] >= gap.THRESHOLD
            ):
                found[seq] = (prior, q)
        prior = q
    require(found and len(found) <= gap.LIMIT, "no trigger or snapshot overflow")
    return queue, found


def read_windows(raw, tag, keys, side):
    rows = iter(csv.reader(io.StringIO(raw.decode())))
    header = next(rows, [])
    require(header[:2] == ["M2G1", tag], "snapshot identity")
    depth, limit, requested, kept, total, frames = map(int, header[2:])
    require(
        (depth, limit) == (gap.DEPTH, gap.LIMIT)
        and requested == kept == len(keys)
        and 0 < frames < total,
        "snapshot coverage",
    )
    windows = {}
    previous = []
    last = 0
    valid = {FRAME, RECEIVE} if side == "pace" else {FRAME, POLL, WRITE, ENQUEUE}
    for key in keys:
        marker = next(rows, [])
        require(marker[:1] == ["hit"], "missing snapshot")
        seq, start, stop = map(int, marker[1:])
        require(
            key == seq
            and start == max(0, stop - depth)
            and last <= stop <= total
            and stop > 0
            and (stop == total or stop % 32 == 0),
            "snapshot position",
        )
        current = []
        group = defaultdict(list)
        for _ in range(start, stop):
            record = tuple(map(int, next(rows, [])))
            require(
                len(record) == 8 and record[0] in valid and min(record) >= 0,
                "invalid snapshot row",
            )
            current.append(record)
            group[record[0]].append(record[1:])
        if last > start:
            require(
                previous[-(last - start) :] == current[: last - start],
                "overlap mismatch",
            )
        previous, last = current, stop
        windows[key] = index_window(group, frames)
    require(next(rows, None) is None, "extra snapshots")
    return windows, frames


def index_window(group, frames):
    """A window can begin inside a write or read. Demand full target coverage."""
    out = {}
    for kind in (ENQUEUE, FRAME):
        out[kind] = {}
        prior = None
        for key, a, b, *reserved in group[kind]:
            require(not any(reserved) and key > 0 and b > 0, "event geometry")
            if kind == FRAME:
                require(key <= frames and b > a, "frame ordinal")
            if prior:
                k, x, y = prior
                require(
                    (key == k + 1 and a >= y)
                    if kind == FRAME
                    else (key > k and a >= x and b >= y),
                    "event order",
                )
            out[kind][key] = (a, b)
            prior = (key, a, b)
    for kind, width, cls in (
        (POLL, 6, stream.ingress.Poll),
        (WRITE, 4, stream.ingress.Span),
        (RECEIVE, 7, stream.ingress.Read),
    ):
        spans = []
        for fields in group[kind]:
            r = cls(*fields[:width])
            require(
                not any(fields[width:]) and r.size > 0 and 0 < r.start <= r.end, "span"
            )
            if kind == POLL:
                require(r.before_us <= r.after_us, "poll interval")
            if kind == RECEIVE:
                require(
                    0 < r.select_ns <= r.awake <= r.start and r.wire_ns > 0,
                    "read interval",
                )
            if spans:
                p = spans[-1]
                require(p.stop == r.at and p.end <= r.start, "span order")
                if kind == RECEIVE:
                    require(
                        p.end <= r.select_ns and p.wire_ns <= r.wire_ns, "read order"
                    )
                if kind == POLL:
                    require(p.after_us <= r.before_us, "poll order")
            spans.append(r)
        out[kind] = spans
    return out


def locate(window, kind, pos):
    for span in window[kind]:
        if span.at <= pos < span.stop:
            return span
    raise ValueError("target bytes outside snapshot")


def targets(raw, queue, keep, last):
    k = 0
    selected = {}
    seq = sample = seal = 0
    previous = -2
    summary = False
    for line in io.BytesIO(raw):
        require(not summary, "events after summary")
        if line.startswith(b"tick,"):
            seq, sample = map(int, line.split(b",")[2:4])
        elif line.startswith(b"seal,"):
            seal = int(line.split(b",")[1])
        elif line.startswith(b"try,") and 3000 <= seq <= last:
            f = stream.Attempt(*map(int, line.split(b",")[1:]))
            if f.channel or f.reason:
                continue
            index = f.acknowledged + f.queued
            require(
                f.seq == seq
                and f.size == 262
                and 0 <= f.sent <= f.queued <= 4
                and sample <= f.start <= f.end
                and index >= previous + 2
                and k < len(queue)
                and queue[k][1:3] == [seq, sample],
                "successful primary identity",
            )
            if seq in keep:
                selected[seq] = (index, f.end)
            previous = index
            k += 1
        elif line.startswith(b"summary,"):
            summary = True
            require(
                tuple(map(int, line.split(b",")[13:16])) == (0, 0, 0), "link failures"
            )
    require(summary and k == len(queue) and selected.keys() == keep, "primary coverage")
    return selected, seal


def wire(files, rate, frame_count, selected):
    """Use the full duplex stream to unwrap DATA and ACK, including post-seal."""
    indices = {i + j for i, _ in selected.values() for j in (0, 1)}
    positions = {}
    ordinal = index = 0

    def lines():
        nonlocal ordinal, index
        for line in io.TextIOWrapper(io.BytesIO(files["pace.log"]), encoding="ascii"):
            if line.startswith("wire,to_go,"):
                ordinal += 1
                if line.split(",", 7)[6] == "1":
                    if index in indices:
                        positions[index] = ordinal
                    index += 1
            yield line

    stats = {"rate": rate, "log": files["router.log"].decode()}
    segments, confirmed = stream.pair_frames(lines(), stats)
    require(
        ordinal == frame_count
        and positions.keys() == indices
        and max(indices) < len(confirmed),
        "unconfirmed target or missing frame",
    )
    return {i: (pos, segments[i]) for i, pos in positions.items()}


def point(seq, item, frames, peer, pace):
    index, end_us = item
    require(seq in peer[ENQUEUE], "enqueue outside snapshot")
    submitted, native = peer[ENQUEUE][seq]
    points = []
    for offset, size in enumerate((256, 6)):
        ordinal, f = frames[index + offset]
        bounds = peer[FRAME].get(ordinal)
        require(
            bounds and bounds == pace[FRAME].get(ordinal), "frame boundary mismatch"
        )
        a, b = bounds
        require(
            f.size == size and size + 10 <= b - a <= size + 10 + (size + 7) // 254,
            "encoded size",
        )
        for pos, expected in ((a, f.first_in), (b - 1, f.last_in)):
            p = locate(peer, POLL, pos)
            tx = locate(peer, WRITE, pos)
            rx = locate(pace, RECEIVE, pos)
            require(
                end_us <= submitted <= p.before_us
                and native <= p.start
                and p.end <= tx.start <= rx.end
                and p.at <= tx.at
                and tx.stop <= p.stop
                and rx.wire_ns == expected,
                "inconsistent enqueue, write or receive",
            )
            points.append((p, tx, rx))
    poll, tx, rx = points[0]
    tail = points[-1][2]
    first, last = frames[index][1], frames[index + 1][1]
    return {
        "seq": seq,
        "poll_wait_us": poll.before_us - submitted,
        "poll_us": (poll.end - poll.start) / 1000,
        "write_wait_us": (tx.start - poll.end) / 1000,
        "write_us": (tx.end - tx.start) / 1000,
        "read_wait_min_us": max(0, rx.start - tx.end) / 1000,
        "to_recv_max_us": (rx.end - tx.start) / 1000,
        "select_us": (rx.awake - rx.select_ns) / 1000,
        "awake_to_read_us": (rx.start - rx.awake) / 1000,
        "read_us": (rx.end - rx.start) / 1000,
        "enqueue_to_tail_us": (tail.end - native) / 1000,
        "first_in_ns": first.first_in,
        "tail_before_ns": last.first_out,
        "tail_after_ns": last.last_out,
    }


def analyze(data, files):
    meta = data["gap_trace"]
    tag = meta["tag"]
    last = 190000 if data.get("sustain") else 3063
    require(
        all(data.get(k) is True for k in ("queue_trace", "incident", "shadow_load"))
        and not any(k in data for k in ("pool_diagnostic", "sensor_replay"))
        and (
            (
                "ingress" not in data
                and data.get("case") == "baseline"
                and type(data.get("sustain")) is int
                and 1 <= data["sustain"] <= 1800
            )
            or ("sustain" not in data and data.get("ingress") is True)
        ),
        "unsupported fixture",
    )
    queue, pairs = hits(files["queue.json"], last)
    require(
        data["pacer_exit"] == 0
        and data["method"] == "duck_state"
        and isinstance(tag, str)
        and re.fullmatch("[0-9a-f]{32}", tag)
        and type(meta["hits"]) is int
        and type(meta["lost"]) is int
        and meta["hits"] == len(pairs)
        and meta["lost"] == 0,
        "host triggers",
    )
    peer, count = read_windows(files["peer.gaps"], tag, pairs, "peer")
    pace, n = read_windows(files["pace.gaps"], tag, pairs, "pace")
    require(count == n, "frame total")
    keep = {row[1] for pair in pairs.values() for row in pair}
    selected, seal = targets(files["mcu.csv"], queue, keep, last)
    frames = wire(files, data["rate"], count, selected)
    result = []
    for key, (a, b) in pairs.items():
        x, y = (
            point(q[1], selected[q[1]], frames, peer[key], pace[key]) for q in (a, b)
        )
        dt = b[3] - a[3]
        result.append(
            {
                "seq": key,
                "control": key == 3008,
                "after_seal": bool(seal and key > seal),
                "gap": dt >= gap.THRESHOLD,
                "skipped": key - a[1] - 1,
                "sample_delta_us": b[2] - a[2],
                "submission_delta_us": dt / 1000,
                "first_input_delta_us": (y["first_in_ns"] - x["first_in_ns"]) / 1000,
                # Transfer occurs within the last send() call. No cross-clock
                # subtraction. Assumes equal rates over two adjacent frames.
                "after_output_min_us": max(
                    0, dt - (y["tail_after_ns"] - x["tail_before_ns"])
                )
                / 1000,
                "prior": x,
                "current": y,
            }
        )
    return {"eligible_for_acceptance": False, "observations": result}


def check(folder):
    data = json.loads((folder / "read.json").read_bytes())
    return analyze(data, stream.capture_files(folder, data))


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("folder", type=Path)
    print(json.dumps(check(p.parse_args().folder), indent=2))
