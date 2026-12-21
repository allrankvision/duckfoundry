"""Join encoded offsets across the private DISARM peer and the byte pacer.

Only the two local programs' explicit CLOCK_MONOTONIC stamps share an
epoch. MCU micros and the pacer's wire stamps stay on their own clocks.
A completed receive is not evidence of the instant a byte reached a socket.
"""

import csv
from bisect import bisect_right
from collections import defaultdict
from typing import NamedTuple

if __package__:
    from .m2_host_timing import require
else:
    from m2_host_timing import require

PULSES = ("postmain", "prewrite", "preread")


class Span(NamedTuple):
    at: int
    size: int
    start: int
    end: int

    @property
    def stop(self):
        return self.at + self.size


class Poll(NamedTuple):
    at: int
    size: int
    before_us: int
    after_us: int
    start: int
    end: int

    @property
    def stop(self):
        return self.at + self.size


class Read(NamedTuple):
    at: int
    size: int
    select_ns: int
    awake: int
    start: int
    end: int
    wire_ns: int

    @property
    def stop(self):
        return self.at + self.size


class Ranges:
    def __init__(self, rows):
        self.rows = rows
        self.offsets = []
        self.total = 0
        last = 0
        for r in rows:
            require(
                r.at == self.total and r.size > 0 and last <= r.start <= r.end,
                "offset or time gap",
            )
            self.offsets.append(r.at)
            last = r.end
            self.total = r.stop

    def get(self, i):
        require(0 <= i < self.total, "missing byte")
        return self.rows[bisect_right(self.offsets, i) - 1]


def take(cls, fields):
    try:
        return cls(*map(int, fields))
    except (TypeError, ValueError) as error:
        raise ValueError("invalid ingress fields") from error


def peer(data, raw):
    records = defaultdict(list)
    for name, *fields in csv.reader(raw.decode().splitlines()):
        require(
            name
            in ("txpoll", "txwrite", "ingress", "enqueued", "postmain", "prewrite"),
            "unknown peer handoff",
        )
        records[name].append(tuple(map(int, fields)))
    ((fast, after, write, opened),) = records["ingress"]
    delay = data["stall_ms"]
    require(
        type(data.get("flush_main")) is bool
        and fast == int(data["flush_main"])
        and opened > 0
        and after == (delay if data["case"] == "postmain" else 0)
        and write == (delay if data["case"] == "prewrite" else 0),
        "peer mode",
    )
    polls = Ranges([take(Poll, row) for row in records["txpoll"]])
    writes = Ranges([take(Span, row) for row in records["txwrite"]])
    require(polls.total == writes.total > 0, "incomplete socket write")
    # The compressed short run jumps from 3063 to 183350. Gaps are
    # legitimate, but neither counter can wrap in this mode.
    seq = stamp = 0
    for key, at in records["enqueued"]:
        require(seq < key and stamp <= at, "non-monotonic enqueue")
        seq, stamp = key, at
    previous = opened
    prev_us = 0
    for row in polls.rows:
        first, last = writes.get(row.at), writes.get(row.stop - 1)
        require(
            previous <= row.start <= row.end <= first.start
            and prev_us <= row.before_us <= row.after_us
            and first.at == row.at
            and last.stop == row.stop,
            "write outside poll batch",
        )
        previous, prev_us = last.end, row.after_us
    return records, polls, writes


def pacer(lines, writes, segments):
    reads = []
    bounds = []
    arrivals = []
    pulses = []
    pending = None
    encoded = 0
    for row in csv.reader(lines):
        require(
            row and (pending is None or row[:2] == ["wire", "to_go"]),
            "orphan byte slice",
        )
        if row[0] == "ingress":
            item = take(Read, row[1:])
            require(
                (
                    not reads
                    or (
                        item.wire_ns >= reads[-1].wire_ns
                        and item.select_ns >= reads[-1].end
                    )
                )
                and 0 < item.select_ns <= item.awake <= item.start <= item.end,
                "pacer read order",
            )
            reads.append(item)
        elif row[0] == "preread":
            pulses.append(tuple(map(int, row[1:])))
        elif row[0] == "delimiter":
            require(len(row) == 2 and int(row[1]) == encoded, "misplaced delimiter")
            encoded += 1
        elif row[0] == "slice":
            a, n = map(int, row[1:])
            require(a == encoded and n > 1, "frame slice offset")
            pending = (a, a + n)
            encoded += n
        elif row[:2] == ["wire", "to_go"]:
            require(pending is not None and len(row) == 11, "missing frame slice")
            a, b = pending
            # rt02 frame.cpp adds a four-byte header and CRC32. cobs.cpp
            # adds one code byte plus one per nonterminal run of 254
            # nonzero bytes. The slice includes the trailing zero only.
            # Test control frames too: shifting their tail can associate
            # the next DATA with another write even in a single recv.
            payload = int(row[10])
            raw = payload + 8
            require(
                0 <= payload <= 256 and raw + 2 <= b - a <= raw + 2 + (raw - 1) // 254,
                "impossible encoded frame length",
            )
            arrivals.append((a, b, int(row[2]), int(row[3])))
            if int(row[6]) == 1:
                require(
                    len(bounds) < len(segments)
                    and tuple(map(int, row[2:])) == tuple(segments[len(bounds)]),
                    "upstream frame identity",
                )
                bounds.append((a, b))
            pending = None
    rx = Ranges(reads)
    require(
        pending is None
        and len(segments) == len(bounds)
        and encoded == rx.total == writes.total,
        "incomplete ingress capture",
    )
    for r in reads:
        # recv may return before write returns. Only write entry is
        # necessarily earlier, including the write supplying the last byte.
        require(writes.get(r.stop - 1).start <= r.end, "receive before send")
    for a, b, first, last in arrivals:
        require(
            rx.get(a).wire_ns == first and rx.get(b - 1).wire_ns == last,
            "slice arrival mismatch",
        )
    return rx, bounds, pulses


def validate_delay(data, records, point):
    case = data["case"]
    delay = data["stall_ms"] * 1_000_000
    for name in PULSES:
        pulses = records[name]
        require(len(pulses) == int(name == case), "handoff pulse count")
        if not pulses:
            continue
        ((start, end),) = pulses
        require(0 < start < end and end - start >= delay, "short handoff pause")
        poll, tx, rx, last_tx = point
        if case == "preread":
            require(rx.awake <= start < end <= rx.start, "pause missed read")
        elif case == "prewrite":
            require(poll.end <= start < end <= tx.start, "pause missed socket write")
        elif data["flush_main"]:
            require(last_tx.end <= start, "primary not flushed before pause")
        else:
            require(end <= poll.start, "pause missed poll")


def check(data, raw, lines, groups, segments):
    records, polls, writes = peer(data, raw)
    reads, bounds, records["preread"] = pacer(lines, writes, segments)
    stamps = [(key, at) for key, at in records["enqueued"] if 3000 <= key <= 3063]
    successful = [g[-1] for (_, ch), g in groups.items() if not ch and not g[-1].reason]
    require(
        [k for k, _ in stamps] == [a.seq for a in successful],
        "primary enqueue coverage",
    )
    observed = []
    target = None
    for (_, stamp), attempt in zip(stamps, successful, strict=True):
        index = attempt.acknowledged + attempt.queued
        require(
            attempt.size == 262
            and [f.size for f in segments[index : index + 2]] == [256, 6],
            "handoff needs full primary",
        )
        a = bounds[index][0]
        b = bounds[index + 1][1] - 1
        poll, tx, rx = polls.get(a), writes.get(a), reads.get(a)
        require(attempt.end <= stamp <= poll.before_us, "primary enqueue order")
        if attempt.seq == data["trigger_seq"]:
            if data["case"] == "postmain" and data["flush_main"]:
                require(polls.get(b) == poll, "incomplete primary poll")
            validate_delay(data, records, (poll, tx, rx, writes.get(b)))
            target = len(observed)
        # Lower/upper brackets from the write call. They include possible
        # descheduling of the reader and the actual receive call.
        observed.append(
            {
                "seq": attempt.seq,
                "poll_wait_us": poll.before_us - stamp,
                "poll_us": poll.after_us - poll.before_us,
                "write_wait_us": (tx.start - poll.end) / 1000,
                "write_us": (tx.end - tx.start) / 1000,
                "to_recv_min_us": max(0, rx.end - tx.end) / 1000,
                "to_recv_max_us": (rx.end - tx.start) / 1000,
                "select_us": (rx.awake - rx.select_ns) / 1000,
                "wake_to_recv_us": (rx.start - rx.awake) / 1000,
                "recv_us": (rx.end - rx.start) / 1000,
                "until_last_input_us": (reads.get(b).end - poll.start) / 1000,
            }
        )
    require(target is not None, "handoff trigger not delivered")
    return observed[target], observed
