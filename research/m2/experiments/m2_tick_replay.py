"""Verified first 64 simulated ticks, no hardware or motion path."""

import argparse
import csv
import struct
import subprocess
import tempfile
from pathlib import Path

if __package__:
    from . import m2_consume_reader as consume
    from . import m2_stream_review as stream
else:
    import m2_consume_reader as consume
    import m2_stream_review as stream

require = consume.require


def batches(folder):
    verified = {}
    stream.review(folder, inputs=verified)
    return verified_batches(verified)


def verified_batches(verified):
    """Consume one verified stream.review result without reopening the archive."""
    files = verified["files"]
    # Compact frozen export packs M2C1 at word 1878 (not the RPC offset).
    block = struct.unpack_from("<1226I", files["board.bin"], 1878 * 4)
    board = consume.decode(block[: consume.length(list(block[: consume.HEADER]))])
    ticks = [
        tuple(map(int, row[1:]))
        for row in csv.reader(files["mcu.csv"].decode().splitlines())
        if row[0] == "tick" and 2999 <= int(row[2]) <= 3063
    ]
    require([r[1] for r in ticks] == list(range(2999, 3064)), "tick coverage")
    first = ticks[0][2]
    samples = {first: 2999}
    writes = iter(board["writes"])
    matched = {m["mcu_order"]: m for m in verified["joint"]["matched"]}
    rows = []
    previous = ticks[0][3]
    for t, row in zip(board["takes"], ticks[1:], strict=True):
        start, seq, sample, check, batch, cmd, source, online, active = row
        require(
            online == active == 1
            and (start, seq, batch, cmd) == (t.start_us, t.tick, t.batch, t.accepted),
            "unsupported or inconsistent selection",
        )
        require(
            previous <= start <= t.take_us <= sample <= check and sample not in samples,
            "clock",
        )
        packets = []
        for index in range(batch):
            w = next(writes)
            match = matched.pop(w.event)
            latest = index + 1 == batch
            require(
                w.source_us in samples
                and previous <= w.rx_us <= t.take_us
                and match["command"] == w.seq
                and match["source"] == samples[w.source_us]
                and match["overwritten"] == (not latest)
                and match["tick"] == (seq if latest else None),
                "invalid receive or dispatch",
            )
            if latest:
                require(
                    w.event == t.selected
                    and w.source_us == source
                    and w.seq == cmd
                    and t.take_us <= t.adopted_us <= sample,
                    "invalid selection",
                )
            packets.append((w.rx_us, w.seq, match["source"], w.source_us))
            previous = w.rx_us
        if not batch:
            require(not source, "idle source")
        rows.append((start, t.take_us, sample, check, packets))
        samples[sample] = seq
        previous = check
    require(not matched, "unused writes")
    return first, rows, verified["joint"]


def timing(folder):
    first, batches_seen, _ = batches(folder)
    rows = []
    for *times, packets in batches_seen:
        require(len(packets) <= 1, "overwritten commands require multi-write replay")
        rows.append((*times, *(packets[0] if packets else (0, 0, 0, 0))))
    return first, rows


def batch_input(first, rows):
    require(len(rows) == 64, "short replay")
    data = [first]
    for *times, packets in rows:
        require(len(times) == 4 and all(len(p) == 4 for p in packets), "batch shape")
        data.extend((*times, len(packets)))
        for packet in packets:
            data.extend(packet)
    return " ".join(map(str, data)) + "\n"


def run_batches(exe, first, rows):
    stage, tick, reason, blocked, checks = subprocess.check_output(
        [exe, "--batches"], input=batch_input(first, rows), text=True, timeout=5
    ).split()
    return stage, int(tick), int(reason), int(blocked), int(checks)


def build(exe):
    subprocess.run(
        [
            "c++",
            "-std=c++17",
            "-O2",
            "-Wall",
            "-Werror",
            "-DM2_OFFLINE_REPLAY",
            str(Path(__file__).with_suffix(".cpp")),
            "-o",
            exe,
        ],
        check=True,
    )


def run(exe, first, rows):
    require(len(rows) == 64, "short replay")
    data = str(first) + "\n" + "".join(" ".join(map(str, r)) + "\n" for r in rows)
    stage, tick, reason = subprocess.check_output(
        [exe], input=data, text=True, timeout=5
    ).split()
    return stage, int(tick), int(reason)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folders", type=Path, nargs="+")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as temp:
        executable = Path(temp) / "replay"
        build(executable)
        for folder in args.folders:
            print(folder, *run(executable, *timing(folder)))
