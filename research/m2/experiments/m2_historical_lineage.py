"""Offline M2T1 provenance. No host/MCU clock subtraction or inferred wire receipts."""

import argparse
import csv
import json
import struct
from collections import Counter
from itertools import pairwise
from pathlib import Path

from m2_host_timing import require
from m2_shadow_load import checked

ROOT = Path(__file__).resolve().parents[1] / "runs"
PINS = {
    "18-link-charged": (
        "627bae16551d4208aaf35a74c67e9c8a13efa3734a28c5f76e21042c27631ce9",
        "be94a9a330e242fb9b3b3d21b7b61c314072aa00d632659f4bf97d2472ae8aac",
    ),
    "19-p0-watch": (
        "fa314277da8cd1e24c4dec1194b46d4846f6445b3b15fd8131eeb929e51eea03",
        "e36a06ec38f494275fd3383850a2cfb5ea9a798c0cdfdcb29fe61e19c867e915",
    ),
    "19-p0-rt": (
        "39c854038679a1bc7bdb368de9890e5748db217a3431bd05383da167ad83841a",
        "64d04ed3fbc0a2613588d43417568ebd45733f0419477323ae33efe9451e85ac",
    ),
    "19-p0-rt02": (
        "fc17b5f56f9e53282b6d979112cb45cbfc89068802ad39b8155b8ad3b87de2db",
        "3d0d1bf209022031fe93299ea34d58103b6c2a554803559cf0a382c8f2db50ef",
    ),
}


def analyze(rx, tx, w, emit=None):
    start, end = w[5:7]
    require(w[3] == end - start + 1 and w[15] == 0 and w[11] == 0, "window")
    frames = {a[0]: a for a in rx}
    require(
        len(frames) == len(rx)
        and all(a[0] < b[0] and a[17] <= b[17] for a, b in pairwise(rx)),
        "RX ordering",
    )
    active = [a for a in rx if start - 1 <= a[0] <= end]
    require(
        active[0][0] == start - 1 and active[-1][0] == end and active[-1][3] == w[7],
        "edges",
    )
    low, high = active[0][3], active[-1][3]
    cmds = [a for a in tx if low <= a[0] <= high]
    require(
        len(cmds) == high - low + 1
        and all(a[0] + 1 == b[0] and a[6] <= b[5] for a, b in pairwise(cmds)),
        "TX continuity",
    )
    by = {}
    for t in cmds:
        require(t[1] in frames, "missing source")
        f = frames[t[1]]
        require(t[3] == 0 and f[1] == t[2] and f[16] <= t[5] <= t[6], "unbound source")
        by[t[0]] = t
    skipped = {
        a[3] + 1 for a, b in pairwise(active) if b[0] == a[0] + 1 and b[3] == a[3] + 2
    }
    counts = Counter(direct=0, repeat=0, skip=0)
    inferred = []
    missing = []
    expired = []
    repeated_sources = []
    visible = {}
    for a, b in pairwise(active):
        span = b[0] - a[0]
        step = b[3] - a[3]
        require(span in (1, 2) and step in (0, 1, 2) and b[5] > 0, "unsupported gap")
        old = by[a[3]]
        if span == 2:
            missing.append(a[0] + 1)
            require(b[4] == 0 and step in (1, 2), "ambiguous missing take")
            if step == 2:
                inferred.append([a[0] + 1, a[3] + 1, by[a[3] + 1][1]])
        else:
            age = (b[1] - old[2]) % 2**32
            if age >= 75000:
                # Previous status is sampled after its command has been taken.
                # A later TX cannot retroactively replace it on that tick.
                nxt = by[a[3] + 1]
                expired.append(
                    {
                        "tick": b[0],
                        "old": a[3],
                        "next": nxt[0],
                        "source": nxt[1],
                        "prior_source_at_sample_us": age,
                        "after_rx_ns": nxt[5] - a[16],
                        "after_locked_ns": nxt[5] - a[17],
                        "next_skipped": step == 2 or a[3] + 1 in skipped,
                    }
                )
        if step == 0:
            require(span == 1 and b[4] == a[4] + b[5], "repeat age")
            counts["repeat"] += 1
        else:
            require(b[4] == 0 and by[b[3]][1] < b[0], "new command age")
            visible[b[3]] = b[0]
            counts["direct"] += 1
            if span == 1 and step == 2:
                counts["skip"] += 1
    # Probe starts without a prior command. Include inferred takes between
    # visible ticks, but never compare the first take to the pre-window echo.
    taken = (i for i in range(low + 1, high + 1) if i not in skipped)
    for previous, current in pairwise(taken):
        delta = (by[current][2] - by[previous][2]) % 2**32
        if delta == 0 or delta >= 2**31:
            repeated_sources.append(current)
    require(
        counts["direct"] + len(inferred) == w[4]
        and counts["skip"] == w[16]
        and len(expired) == w[10]
        and len(repeated_sources) == w[17],
        "counter disagreement",
    )
    require(
        counts["direct"] + len(inferred) + counts["skip"] == high - low, "unaccounted"
    )
    hidden = {cmd: tick for tick, cmd, _ in inferred}
    require(
        all(by[cmd][1] < tick for cmd, tick in hidden.items()),
        "impossible inferred source",
    )
    if emit is not None:
        for cmd in range(low + 1, high + 1):
            t = by[cmd]
            status = (
                "skipped"
                if cmd in skipped
                else "inferred"
                if cmd in hidden
                else "observed"
            )
            emit(
                (cmd, t[1], t[2], t[5], t[6], status, visible.get(cmd, hidden.get(cmd)))
            )
    return {
        "window": w[3],
        "tx": high - low,
        **counts,
        "missing": missing,
        "inferred": inferred,
        "reused_sources": repeated_sources,
        "expired": expired,
        "after_previous_publication": sum(e["after_locked_ns"] > 0 for e in expired),
        "skip_ids": sorted(skipped),
    }


def read_window(name):
    folder = ROOT / ("m2-controller-202612" + name) / "probe01"
    info, summary = (
        json.loads(checked((folder / f).read_bytes(), pin))
        for f, pin in zip(("info.json", "summary.json"), PINS[name], strict=True)
    )
    require(info["format"] == "M2T1" and not info["error"], "invalid capture")
    rx, tx = (
        list(
            struct.iter_unpack(
                fmt, checked((folder / f"tape{i}.bin").read_bytes(), info["sha256"][i])
            )
        )
        for i, fmt in enumerate(("<16I2Q", "<5I2Q"))
    )
    return rx, tx, summary["words"]


def audit(name, emit=None):
    return analyze(*read_window(name), emit)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--ledger", type=Path)
    args = parser.parse_args()
    if args.ledger:
        with args.ledger.open("x", newline="") as f:
            writer = csv.writer(f)
            writer.writerow(
                [
                    "run",
                    "command",
                    "source_frame",
                    "sample_us",
                    "begin_ns",
                    "return_ns",
                    "status",
                    "take_tick",
                ]
            )
            result = {
                name: audit(name, lambda row, name=name: writer.writerow((name, *row)))
                for name in PINS
            }
    else:
        result = {name: audit(name) for name in PINS}
    print(json.dumps(result))
