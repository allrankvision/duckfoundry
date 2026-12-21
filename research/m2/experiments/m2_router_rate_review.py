"""Separate Router launch observations from an older conditional wire-time bound.

Only read archived M2T1 records. One Linux clock, no device or service access.
"""

import argparse
import hashlib
import json
import struct
from pathlib import Path

import m2_archive_clock as archive
from m2_archive_clock import require

ABI = "9e841b271ed727c951a69cb4503ae0962f655f0cc40fbd1031b1ecd9c0bb918e"
# Raw 80 byte command and at least 240 bytes in the first reflecting state.
# Conditional on uncompressed 8N1 transmission in order. Do not include framing,
# diagnostics, Linux routing, or the MCU wait. Their costs can only add time.
BITS = (80 + 240) * 10
SCALE = 10**9


def screen(observations):
    require(
        observations and all(type(ns) is int and ns > 0 for _, ns in observations),
        "nonpositive interval",
    )
    seq, best = min(observations, key=lambda r: r[1])

    # Allow clock intervals to be 5% longer and pad both timestamps outwards.
    def upper(ns):
        return ((ns + 2 * archive.PAD_NS) * 105 + 99) // 100

    return {
        "n": len(observations),
        "echo_frame": seq,
        "minimum_ns": best,
        "padded_ns": upper(best),
        "minimum_bps": (BITS * SCALE + upper(best) - 1) // upper(best),
        "too_short": {
            str(rate): sum(upper(ns) * rate < BITS * SCALE for _, ns in observations)
            for rate in (115200, 230400, 460800, 1000000, 2000000)
        },
    }


def audit(root, label):
    checked = archive.audit(root, label)
    require(
        hashlib.sha256((root / "sketch/protocol.h").read_bytes()).hexdigest() == ABI,
        "packet ABI",
    )
    info = json.loads((root / "info.json").read_bytes())

    def read(index, fmt):
        raw = (root / f"tape{index}.bin").read_bytes()
        require(
            hashlib.sha256(raw).hexdigest() == info["sha256"][index], "trace changed"
        )
        return struct.iter_unpack(fmt, raw)

    tx = {t[0]: t for t in read(1, "<5I2Q")}
    elapsed = []
    for row in read(0, "<16I2Q"):
        if 3000 <= row[0] <= 183000 and row[4] == 0:
            cmd = tx[row[3]]
            require(cmd[3] == 0 and cmd[1] < row[0], "not DISARM or invalid source")
            elapsed.append((row[0], row[16] - cmd[5]))
    require(len(elapsed) == checked["adoptions"] == 90000, "incomplete echoes")
    return screen(elapsed)


def launch(folder):
    def read(name):
        return json.loads((folder / (name + ".json")).read_bytes())

    require(read("connection") == {"visible": 1, "ready": True}, "connection")
    cleaned = read("cleaned")
    require(cleaned["removed"] is True and 0 < cleaned["elapsed_s"] < 60, "route")
    require(
        read("once")["script"]
        == (folder.parent / "approved-source.sha256").read_text().strip(),
        "program mismatch",
    )
    record = read("inventory")
    require(
        record["profile"] == "router-launch"
        and record["manifest"] == "systemd-mainpid-v1"
        and record["hardware_clearance"] is False
        and record["negotiated_rate"] is None
        and record["history_verified"] is False,
        "unsupported scope",
    )
    svc = record["service"]
    actual = record["running"]
    require(
        svc["source"] == "bus"
        and svc["main_pid_match"] is True
        and record["argv_matches_service"] is True
        and svc["command"] == actual["command"],
        "unmatched launch",
    )
    return {
        "configured": svc["command"]["serial"],
        "program_class": svc["path"],
        "running_matches_disk": actual["running_file_matches"],
        "pid_spaces": record["pid_spaces"]["status"],
        "negotiated_rate": None,
        "hardware_clearance": False,
    }


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("runs", type=Path)
    p.add_argument("onsite", type=Path)
    args = p.parse_args()
    print(
        json.dumps(
            {
                "launch": launch(args.onsite),
                "historical": {
                    label: audit(
                        args.runs / f"m2-controller-20261219-p0-{suffix}" / "probe01",
                        label,
                    )
                    for label, suffix in (("rt01", "rt"), ("rt02", "rt02"))
                },
            },
            indent=2,
        )
    )
