"""Run the archived DISARM link in memory and cross-check the sender and taker.

No device or router. The ACK-only control computes but never enqueues commands.
Vary host polling phase in 1 ms increments, keeping the MCU unchanged.
"""

import argparse
import csv
import hashlib
import itertools
import os
import subprocess
import tempfile
from collections import defaultdict, namedtuple
from pathlib import Path

import verify_m2_joint as joint

ROOT = Path(__file__).resolve().parent
PIN = "a8109423683c46067b6b2e2bf1f1edae014aa9e692c70d1cc8d3d12470eb00da"
KEYS = ["mbps", "poll_ms", "pause_ms", "extra_ms", "mode"]
Packet = namedtuple("Packet", "frame report ch size id first tries sent read taken_us")
MODES = ["ack", "both", "shift", "shift2", "shift3", "shift4", "shift5"]
DURATION = 5000


def build(exe, sanitize):
    sketch = joint.ARCHIVE
    lib = sketch / "libraries/Arduino_RouterBridge/src/seriallink"
    src = [
        sketch / name
        for name in ("sketch.ino", "measured_seat_session.h", "protocol.h")
    ]
    src.extend(sorted(lib.glob("*.[ch]*")))
    assert hashlib.sha256(b"".join(p.read_bytes() for p in src)).hexdigest() == PIN
    # Drop the fixture's console output only, retain the original critical sections.
    code = joint.native.extract(sketch, False).split("  if(seq>=2999 && seq<3063)", 1)[
        0
    ]
    header = src[1].read_text()
    probe = header[
        header.index("namespace m2link {") : header.index("} // namespace m2link") + 1
    ]
    retry = header[
        header.index("inline bool retry(") : header.index(
            "inline void report(", header.index("inline bool retry(")
        )
    ]
    driver = (ROOT / "m2_duplex.cpp").read_text()
    unit = exe.with_suffix(".cpp")
    unit.write_text(code + "}\n" + probe + "\n" + retry + driver)
    flags = (
        ["-fsanitize=address,undefined", "-fno-sanitize-recover=all"]
        if sanitize
        else []
    )
    subprocess.run(
        [
            os.environ.get("CXX", "clang++"),
            "-std=c++17",
            "-O1",
            *flags,
            "-I",
            sketch,
            "-I",
            lib,
            unit,
            *sorted(lib.glob("*.cpp")),
            "-o",
            exe,
        ],
        check=True,
    )


def check_host(states, commands):
    # All arrivals at a poll publish before the sender wakes. Recheck the
    # newest frame at a deferred deadline, even if no other packet has arrived.
    f = joint.linux.Fixture(joint.ARCHIVE.parent, "rt02", False)
    received = defaultdict(list)
    for p in states:
        if 0 <= p.read < DURATION:
            received[p.read].append(p.frame)
    sent = []
    wake = None
    for ms in range(DURATION):
        if ms not in received and ms != wake:
            continue
        ns = 10**9 + ms * 10**6
        for frame in received[ms]:
            f.receive(3000 + frame, 10**6 + frame * 10000, ns, 0)
        n = len(f.sent)
        delay = f.dispatch(ns)
        assert delay % 10**6 == 0
        wake = ms + delay // 10**6 if delay else None
        if len(f.sent) != n:
            ident, sample, mode, (source,) = f.sent[-1]
            assert not mode and sample == 10**6 + (source - 3000) * 10000
            sent.append((ident, source - 3000, ms))
    assert sent == [(p.id, p.frame, p.first) for p in commands]
    return DURATION // 20 - len(sent)


def check_probe(commands, words):
    assert len(words) == 49 and words[3] == 499
    events = {}
    for p in commands:
        assert p.sent == p.first and p.read >= p.sent
        take = ((p.read + 3) // 10) * 10000 + 6500
        events[take] = p
    for p in commands:
        take = ((p.read + 3) // 10) * 10000 + 6500
        assert p.taken_us == (take if events[take] == p else -1)
    prior = None
    expired = old = invalid = adopted = seq_errors = peak = 0
    for i in range(1, DURATION // 10):
        now = i * 10000 + 50
        p = events.get(i * 10000 - 3500)
        if prior:
            age = now - prior.frame * 10000
            peak = max(peak, age)
            expired += age >= 75000
            old += now - (prior.taken_us + 3550) >= 75000
        if p:
            invalid += now - p.frame * 10000 >= 75000
            seq_errors += prior is not None and p.id != prior.id + 1
            prior = p
            adopted += 1
    assert [words[i] for i in (4, 9, 10, 11, 16, 22)] == [
        adopted,
        old,
        expired,
        invalid,
        seq_errors,
        peak,
    ]
    return len(commands) - len(events), peak, expired, invalid, seq_errors, words[8]


def simulate(exe, case, packets):
    *params, mode = case
    raw = subprocess.run(
        [exe],
        input=" ".join(map(str, [*params, MODES.index(mode)])),
        check=False,
        capture_output=True,
        text=True,
        timeout=10,
    )
    if raw.returncode:
        raise RuntimeError((case, raw.stderr))
    rows = [Packet(*map(int, r.split(","))) for r in raw.stdout.splitlines()]
    packets.writerows((*case, *p) for p in rows)
    main = [p for p in rows if p.ch == 0]
    aux = [p for p in rows if 0 < p.ch < 13 and p.first >= 0]
    commands = [p for p in rows if p.ch == 13]
    rejected = {p.frame for p in main if p.sent < 0}
    assert [p.frame for p in main] == list(range(DURATION // 10))
    assert all(p.report == i - sum(r < i for r in rejected) for i, p in enumerate(main))
    assert all((p.first < 0) == (p.frame in rejected) for p in rows if 0 < p.ch < 13)
    if not rejected:
        assert len(aux) == 110
    skipped = check_host(main, commands)
    stats = [None] * 6
    if mode != "ack":
        stats = check_probe(commands, list(map(int, raw.stderr.split())))
    else:
        assert all(p.sent < 0 and p.read < 0 for p in commands)
    return [
        *case,
        len(rejected),
        len(aux),
        sum(p.sent < 0 for p in aux),
        max(p.read - p.frame * 10 for p in main if p.read >= 0),
        skipped,
        *stats,
    ], rejected


def run(output, sanitize):
    output.mkdir(parents=True, exist_ok=False)
    with (
        tempfile.TemporaryDirectory() as tmp,
        (output / "packets.csv").open("w", newline="") as log,
        (output / "summary.csv").open("w", newline="") as table,
    ):
        exe = Path(tmp) / "duplex"
        build(exe, sanitize)
        packets, summary = csv.writer(log), csv.writer(table)
        packets.writerow([*KEYS, *Packet._fields])
        summary.writerow(
            KEYS
            + [
                "main_lost",
                "aux_offered",
                "aux_lost",
                "max_read_ms",
                "unsent_slots",
                "overwritten",
                "max_prior_us",
                "expired_ticks",
                "invalid_incoming",
                "sequence_errors",
                "probe_bits",
                "new_losses",
                "recovered",
            ]
        )
        for params in itertools.product([1, 2], [1, 3, 6], [0, 12, 25, 65], [0, 3, 7]):
            for mode in MODES[: params[1] + 1]:
                row, lost = simulate(exe, (*params, mode), packets)
                if mode == "ack":
                    base = lost
                summary.writerow([*row, len(lost - base), len(base - lost)])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--sanitize", action="store_true")
    args = parser.parse_args()
    run(args.output, args.sanitize)
