"""Offline single-run ledger. Local peer bytes, simulated MCU, no physical release claim."""

import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

from m2_host_timing import require
from m2_shadow_load import COMMAND, checked

SKETCH = (
    Path(__file__).resolve().parents[1]
    / "runs/m2-controller-20261219-p0-rt02/probe01/sketch"
)


def build(folder):
    ino = checked(
        (SKETCH / "sketch.ino").read_bytes(),
        "fd2d43fda3391bab7bea0c379ae63420e125814bdf8934d76ab8fc3877942cf5",
    ).decode()
    (folder / "protocol.h").write_bytes(
        checked(
            (SKETCH / "protocol.h").read_bytes(),
            "9e841b271ed727c951a69cb4503ae0962f655f0cc40fbd1031b1ecd9c0bb918e",
        )
    )

    def block(a, b):
        i = ino.index(a)
        return ino[i : ino.index(b, i)]

    (folder / "receive.inc").write_text(
        block("static void receiveCommand(", "static void receiveCal(")
    )
    (folder / "take.inc").write_text(
        block(
            "    CommandPacket cmd;\n    uint32_t commandRxUs",
            "    if (got && cmd.mode == DISARM) {",
        )
        + block(
            "    if (got && cmd.mode == DISARM) {\n      acceptedSeq=",
            "    setTorqueEnable(false);",
        )
    )
    (folder / "echo.inc").write_text(
        block("    s.commandSeq = acceptedSeq;", "    s.periodUs = period;")
    )
    exe = folder / "replay"
    subprocess.run(
        [
            os.getenv("CXX", "c++"),
            "-std=c++17",
            "-DM2_OFFLINE_REPLAY",
            "-I",
            str(folder),
            str(Path(__file__).with_suffix(".cpp")),
            "-o",
            str(exe),
        ],
        check=True,
    )
    return exe


def identity(packet):
    fields = COMMAND.unpack(bytes.fromhex(packet))
    require(
        fields[0] == b"DQC1" and fields[2] != 0 and not any(fields[3:7]),
        "not ordinary DISARM",
    )
    return fields[1:3]


def match(row):
    # Strictly scoped to one sender lifetime and a complete, ordered peer stream.
    queued = []
    ledger = []
    for i, a in enumerate(row["attempts"], 1):
        require(
            a["attempt"] == i and 0 <= a["arrival_ns"] <= a["end_ns"], "bad attempt"
        )
        seq, source = identity(a["packet"])
        kind = a["result"]
        require(kind in ("queued", "expired", "stopped", "replaced"), "ambiguous write")
        entry = {
            "attempt": i,
            "frame": a["frame"],
            "seq": seq,
            "source_us": source,
            "local": kind,
            "peer": False,
        }
        if kind == "queued":
            queued.append(a["packet"])
            entry["peer"] = True
        ledger.append(entry)
    require(queued == row["peer_packets"], "peer mismatch")
    keys = [identity(p) for p in queued]
    require(len(keys) == len(set(keys)), "ambiguous identity")
    return ledger


def replay(exe, ticks):
    payload = "".join(
        f"{t} {len(packets)} " + " ".join(packets) + "\n" for t, packets in ticks
    )
    lines = subprocess.check_output([str(exe)], input=payload, text=True).splitlines()
    out = []
    for (t, packets), line in zip(ticks, lines, strict=True):
        batch, seq, source, echo, age = map(int, line.split())
        require(batch == len(packets), "batch")
        if packets:
            require(
                (seq, source) == identity(packets[-1]) and echo == seq and age == 0,
                "take mismatch",
            )
        out.append(
            {
                "at": t,
                "batch": batch,
                "picked": [seq, source] if batch else None,
                "echo": echo,
                "age_us": age,
            }
        )
    return out


def run(exe, row):
    ledger = match(row)
    packets = row["peer_packets"]
    ticks = [((identity(p)[1] + 10000) & 0xFFFFFFFF, [p]) for p in packets]
    end = ticks[-1][0] if ticks else 30070000
    ticks.append(((end + 10000) & 0xFFFFFFFF, []))
    separate = replay(exe, ticks)
    together = replay(exe, [(end, packets), ((end + 10000) & 0xFFFFFFFF, [])])
    for e in ledger:
        key = [e["seq"], e["source_us"]]
        for name, records in (("separate", separate), ("together", together)):
            e[name] = (
                "not_sent"
                if not e["peer"]
                else (
                    "taken"
                    if any(t["picked"] == key for t in records)
                    else "overwritten"
                )
            )
        e["false_seq_match"] = not e["peer"] and any(
            t["batch"] and t["echo"] == e["seq"] for t in separate
        )
    return {
        "case": row["case"],
        "ledger": ledger,
        "separate": separate,
        "together": together,
        "hardware_clearance": False,
    }


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as d:
        exe = build(Path(d))
        for line in Path(sys.argv[1]).read_text().splitlines():
            print(json.dumps(run(exe, json.loads(line))))
