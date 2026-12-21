"""Offline retention stress using two pinned rt archives and the Go test overlay.

MCU sample times and successful notification counts are historical. Segment
sizes, order within each sample, prefix and all ACK times are synthetic.
No estimate here is a measured Router queue or a cross-clock latency.
"""

import argparse
import hashlib
import json
import os
import struct
import subprocess
from pathlib import Path

import m2_archive_clock as clock
import m2_router_timing as timing

# Complete MsgPack notifications in the C++ peer, including method and envelope.
# Main packets with the optional error detail still need two slots.
SIZES = {0: 262, 2: 266, 3: 239, 4: 175, 5: 240, 6: 263, 7: 52, 10: 130, 11: 47, 12: 50}
SOURCE_PINS = {
    "scs_bus.h": "0ff2d7953d6a85939ab0900a3332369ad25836d91d239ba3f4397f68ea7e3ff5",
    "protocol.h": "9e841b271ed727c951a69cb4503ae0962f655f0cc40fbd1031b1ecd9c0bb918e",
    "libraries/Arduino_RouterBridge/src/bridge.h": "fcef527b427183be13134e83ecc39e2a70c5265425ff84289e98b0d21f59397b",
    "libraries/Arduino_RouterBridge/src/seriallink/link.cpp": "f9938a35bdb5f421908862ecfdd3ddd41b306e734667585f23c2b165c0e45863",
}
PREFIX = 1 << 17
EVENT = struct.Struct("<QHH")
RUN = "ABCDEFGHIJKLMNOPQRSTUVWXYZ"
require = clock.require


def stats(count):
    return {
        "protocol": "reliable",
        "sessions": 1,
        "m2_pair_v1": {"mcu": 7, "router": 8, "rate": 1000000, "run": RUN},
        "current": dict(
            zip(
                timing.pair.COUNTERS, (1, 0, 0, count, count, count, count), strict=True
            )
        ),
    }


def source(root, label):
    result = clock.audit(root, label)
    for path, pin in SOURCE_PINS.items():
        require(
            hashlib.sha256((root / "sketch" / path).read_bytes()).hexdigest() == pin,
            "different packet ABI",
        )
    words = json.loads((root / "clock.json").read_bytes())["words"]
    frames = [
        (r[0], r[1])
        for r in struct.iter_unpack("<16I2Q", (root / "tape0.bin").read_bytes())
        if 3000 <= r[0] < 183000
    ]
    require(
        words[8:10] == [262400, 0]
        and words[13] == 180000
        and words[14] == len(frames) == result["samples"] - 1,
        "window",
    )
    require(0 < words[11] <= 12, "truncated event log")
    failures = []
    for i in range(78, 78 + 4 * words[11], 4):
        require(
            words[i + 3] & 65535 == 262 and words[i + 1] & 255 == 0,
            "unexpected main packet",
        )
        failures.append(words[i])
    sizes = []
    for ch, success in enumerate(words[19:78:5], 1):
        if success:
            require(ch in SIZES, "unknown successful channel")
            sizes.extend([SIZES[ch]] * success)
    require(len(sizes) < len(frames), "auxiliary input count")
    return frames, sizes, failures


def plan(path, frames, aux, failures, width):
    """Evenly place auxiliary messages; sample the last main segment before each refusal."""
    selected = {3000, frames[-1][0]}
    selected.update(seq - 1 for seq in failures)
    first = frames[0][1]
    sizes = aux if width == "channels" else [256 if width == 1 else 257] * len(aux)
    expected = {}
    n = 0
    with path.open("xb") as f:

        def emit(at, size, keep=False):
            nonlocal n
            n += 1
            f.write(EVENT.pack(at, size, int(keep)))
            if keep:
                expected[n] = (n, size, at, n, at + 1, at + 2, at + 3, 4)

        for i in range(PREFIX):
            emit((i + 1) * 1000, 1)
        for index, (seq, sample) in enumerate(frames, 1):
            t = (PREFIX + 1 + sample - first) * 1000
            emit(t, 256, seq == 3000)
            emit(t + 10, 6, seq in selected)
            pos = (index - 1) * len(sizes) // len(frames)
            if index * len(sizes) // len(frames) != pos:
                packet = sizes[pos]
                emit(t + 20, min(256, packet))
                if packet > 256:
                    emit(t + 30, packet - 256)
    require(
        n == PREFIX + 2 * len(frames) + sum((size + 255) // 256 for size in sizes)
        and n > timing.HISTORY,
        "expected wrap",
    )
    require(len(expected) == len(failures) + 3, "missing sample before refusal")
    return n, expected


def verify(path, total, expected):
    ids = list(expected)
    edge = ids[0] + timing.HISTORY - 1
    results = {}
    for suffix, n, need in (
        ("end", total, ids),
        ("edge", edge, ids),
        ("next", edge + 1, ids[1:]),
    ):
        raw = Path(str(path) + "." + suffix).read_bytes()
        rows, report = timing.history_coverage(raw, stats(PREFIX), stats(n), need)
        require(rows == {i: expected[i] for i in need}, "altered history")
        results[suffix] = report
    require(
        results["edge"]["commits_before_overwrite"] == 0
        and results["next"]["first_possible"] == ids[1],
        "off-by-one",
    )
    return results


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("test", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    args.output.mkdir()
    runs = Path(__file__).resolve().parents[1] / "runs"
    summary = []
    for label, suffix in (("rt01", "rt"), ("rt02", "rt02")):
        frames, aux, failures = source(
            runs / f"m2-controller-20261219-p0-{suffix}" / "probe01", label
        )
        for width in (1, 2, "channels"):
            p = args.output / f"{label}-{width}"
            count, expected = plan(p, frames, aux, failures, width)
            with p.with_suffix(".log").open("xb") as log:
                subprocess.run(
                    [
                        args.test.resolve(),
                        "-test.run=^TestM2ArchiveRetention$",
                        "-test.v",
                    ],
                    check=True,
                    timeout=20,
                    env={**os.environ, "M2_REPLAY": str(p.resolve())},
                    stdout=log,
                    stderr=subprocess.STDOUT,
                )
            reports = verify(p, count, expected)
            summary.append(
                {
                    "archive": label,
                    "main_samples": len(frames),
                    "elapsed_mcu_us": frames[-1][1] - frames[0][1],
                    "aux_messages": len(aux),
                    "aux_model": width,
                    "synthetic_prefix": PREFIX,
                    "modeled_segments": count - PREFIX,
                    "refusals": failures,
                    "retention": reports,
                    "hardware_clearance": False,
                }
            )
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
