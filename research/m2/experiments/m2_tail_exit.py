"""Offline command timing and synthetic revocation replay. No device I/O."""

import argparse
import csv
import hashlib
import json
import os
import subprocess
import tempfile
from pathlib import Path

import m2_consume_reader as consume
import m2_exit_boundary as boundary
import m2_host_timing as host
import m2_tail_cycle_review as cycle
from m2_host_timing import require


def copy_headers(work, fw):
    for name, digest in boundary.PINS.items():
        if not name.endswith(".h"):
            continue
        root = boundary.DATA if name in ("m2_local_data.h", "m2_local_skill.h") else fw
        data = (root / name).read_bytes()
        require(hashlib.sha256(data).hexdigest() == digest, name)
        (work / name).write_bytes(data)


def compile_gate(work, fw, source=Path(__file__).with_suffix(".cpp")):
    copy_headers(work, fw)
    exe = work / "gate"
    subprocess.run(
        [
            os.getenv("CXX", "clang++"),
            "-std=c++17",
            "-DM2_OFFLINE_REPLAY",
            "-fsanitize=address,undefined",
            "-fno-sanitize-recover=all",
            "-I",
            work,
            source,
            "-o",
            exe,
        ],
        check=True,
    )
    return exe


def reverse_path(folder, events):
    # Only the isolated DISARM producer emits 98-byte DATA here. The pacer
    # does not log payload bytes. Match the complete stream, including stop.
    raw = (folder / "host.bin").read_bytes()
    require(raw[:4] == b"M2H2", "missing terminal trace")
    sends = [r for r in host.decode(raw) if r.outcome == host.SENT]
    stop = host.Stop(*host.FOOT.unpack_from(raw, len(raw) - host.FOOT.size))
    wire = list(csv.reader((folder / "pace.log").read_text().splitlines()))
    (epoch,) = [int(r[1]) for r in wire if r[0] == "epoch"]
    (zero,) = [
        int(r[2])
        for r in csv.reader((folder / "mcu.csv.ack").read_text().splitlines())
        if r[0] == "applied_count"
    ]
    frames = [
        (epoch + int(r[2]), epoch + int(r[5]))
        for r in wire
        if r[:2] == ["wire", "to_cpp"] and r[6] == "1" and r[10] == "98"
    ]
    received = [(int(r[1]), int(r[2]), int(r[3])) for r in events if r[0] == "rx"]
    require(len(frames) == len(received) == len(sends) + 1, "return count")
    paired = {}
    for tx, (first, last), (rx, cmd, source) in zip(
        [*sends, stop], frames, received, strict=True
    ):
        require(
            (tx.command, 0 if tx is stop else tx.sample_us) == (cmd, source)
            and tx.begin <= first <= last < zero + (rx + 1) * 1000
            and cmd not in paired,
            "return identity or clock",
        )
        paired[cmd] = (tx, last, rx)
    return zero, paired


def measure(folder, observations, frozen, events):
    zero, paired = reverse_path(folder, events)
    takes = {r.tick: r for r in frozen["takes"]}
    for obs in observations:
        seq = obs["source"]
        if obs["followup_status"] != "taken" or seq + 1 not in takes:
            continue
        tick = obs["followup_tick"]
        (w,) = [
            w for w in frozen["writes"] if frozen["chosen"].get(w.event) == takes[tick]
        ]
        tx, wire, rx = paired[w.seq]
        start = zero + w.source_us * 1000
        require(
            tx.source == seq
            and rx == w.rx_us
            and tx.begin - start == obs["sample_to_send_ns"],
            "command trace mismatch",
        )
        check = takes[seq + 1].take_us
        require(
            obs["next_take_lower_us"] <= check - rx <= obs["next_take_upper_us"],
            "take bounds",
        )
        yield {
            "source": seq,
            "tick": tick,
            "rx_after_take_us": rx - check,
            "wire_before_take_ns": zero + check * 1000 - wire,
            "entry_after_take_us": w.entry_us - check,
            "rx_to_take_us": takes[tick].take_us - rx,
            "sample_to_host_ns": tx.rx_ns - start,
            "gate_left_ns": max(0, tx.gate - tx.rx_ns),
            "request_delay_ns": tx.requested - tx.rx_ns,
            "host_lock_ns": tx.acquired - tx.attempt,
            "host_to_send_ns": tx.begin - tx.rx_ns,
            "send_to_wire_ns": wire - tx.begin,
            "wire_to_entry_ns": zero + w.entry_us * 1000 - wire,
        }


def window_rows(frozen, events):
    ticks = {int(r[2]): int(r[4]) for r in events if r[0] == "tick"}
    commands = {
        t.tick: w for w in frozen["writes"] if (t := frozen["chosen"].get(w.event))
    }
    rows = []
    for t in frozen["takes"]:
        w = commands.get(t.tick)
        rows.append(
            (
                t.tick,
                t.take_us,
                ticks[t.tick],
                w.seq if w else 0,
                w.source_us if w else 0,
            )
        )
    return rows


def replay(exe, frozen, events):
    rows = window_rows(frozen, events)
    text = "".join(" ".join(map(str, row)) + "\n" for row in rows)
    result = subprocess.run(
        [exe], input=text, capture_output=True, text=True, timeout=5, check=True
    )
    for expected, line in zip(range(3), result.stdout.splitlines(), strict=True):
        mode, tick, at, age, blocked, later = map(int, line.split())
        require(mode == expected, "mode")
        prior = None
        for i, t, c, seq, source in rows:
            receive = bool(seq and (mode != 1 or i <= 3036))
            if prior is not None and ((mode == 2 and i == 3037) or t - prior >= 75000):
                require(
                    (i, t, t - prior, int(receive)) == (tick, at, age, blocked),
                    "trip before renewal",
                )
                break
            if receive:
                prior = source
            if prior is not None and c - prior >= 75000:
                require(
                    (i, c, c - prior, 0) == (tick, at, age, blocked), "commit expiry"
                )
                break
        else:
            require(not any((tick, at, age, blocked, later)), "spurious trip")
        if tick:
            require(
                later
                == sum(
                    1
                    for i, _, _, seq, _ in rows
                    if seq and i > tick and (mode != 1 or i <= 3036)
                ),
                "later intents",
            )
        yield {
            "mode": mode,
            "trip": tick,
            "age_us": age,
            "blocked": blocked,
            "later": later,
        }


def run(root, fw):
    paths = []
    gates = []
    order = []
    with tempfile.TemporaryDirectory() as tmp:
        exe = compile_gate(Path(tmp), fw)
        for file in sorted(root.glob("*/*/*/read.json")):
            folder = file.parent
            meta, observations, _ = cycle.inspect(folder)
            order.append(meta)
            events = list(csv.reader((folder / "mcu.csv").read_text().splitlines()))
            frozen = consume.decode(
                json.loads((folder / "blocks.json").read_bytes())[2]
            )
            key = str(folder.relative_to(root))
            paths.extend(
                dict(trial=key, **r)
                for r in measure(folder, observations, frozen, events)
            )
            gates.extend(dict(trial=key, **r) for r in replay(exe, frozen, events))
    cycle.check_schedule(sorted(order, key=lambda r: r[1]))
    return paths, gates


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    results = run(args.root, Path(os.environ["M2_SUPERVISOR_FW"]))
    args.output.mkdir()
    for name, rows in zip(("paths", "gates"), results, strict=True):
        with (args.output / (name + ".csv")).open("w") as f:
            writer = csv.DictWriter(f, fieldnames=list(rows[0]))
            writer.writeheader()
            writer.writerows(rows)
