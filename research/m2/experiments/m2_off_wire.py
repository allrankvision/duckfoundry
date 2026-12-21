"""Offline yaw01 release review. python m2_off_wire.py capture.json

Input is one complete release episode starting with broadcast torque off.
Use the external byte rows of m2_wire_review, plus episode_evidence and
tail_evidence identifying the independently observed boundaries. Keep all
traffic through the tail, including gain servicing and late replies. Times
are unwrapped microseconds. No time cutoff is inferred from a retry timeout.
Only chronological association is possible. The register is absent in the
reply and the same read also occurs during gain servicing. Never infer
request ownership, physical output or permission to move from this report.
"""

import hashlib
import json
import sys
from collections import Counter
from pathlib import Path

IDS = tuple(10 * bank + i for bank in (1, 2, 3) for i in range(5))


def require(value, reason):
    if not value:
        raise ValueError(reason)


def number(value):
    require(type(value) is int and value >= 0, "invalid_integer")
    return value


def packets(record):
    require(
        record["kind"] in ("independent_uart", "synthetic")
        and record["clock"] == "unwrapped_mcu_us",
        "observer",
    )
    for name in (
        "capture",
        "direction_evidence",
        "sync_evidence",
        "episode_evidence",
        "tail_evidence",
    ):
        require(type(record[name]) is str and record[name].strip(), "missing_" + name)
    for name in ("epoch", "window_seq", "relative_error_bound_us"):
        number(record[name])
    require(
        record["complete"] is True
        and number(record["dropped_bytes"]) == number(record["framing_errors"]) == 0,
        "capture_loss",
    )
    prev = number(record["start_us"])
    end = number(record["stop_us"])
    rows = record["bytes"]
    require(isinstance(rows, list) and rows, "empty_capture")
    base = number(rows[0]["index"])
    for i, row in enumerate(rows):
        require(number(row["index"]) == base + i, "index_gap")
        require(
            prev <= number(row["start_us"]) < number(row["stop_us"]) <= end,
            "time_order",
        )
        prev = row["stop_us"]
        require(
            number(row["value"]) <= 255 and row["direction"] in ("tx", "rx"),
            "invalid_byte",
        )
    i = 0
    while i < len(rows):
        first = rows[i]
        j = i
        while j < len(rows) and rows[j]["value"] == 255:
            j += 1
        require(j - i in (2, 3) and j + 2 <= len(rows), "invalid_header")
        size = rows[j + 1]["value"]
        stop = j + 2 + size
        require(size >= 2 and stop <= len(rows), "invalid_length")
        require(
            all(r["direction"] == first["direction"] for r in rows[i:stop]),
            "direction_change",
        )
        body = bytes(r["value"] for r in rows[j:stop])
        # yaw01 readRegister can prefix a retry sequence with an extra FF.
        # setTorqueEnable(false) never does. A third FF could be stale TX.
        if first["direction"] == "tx" and body[:-1] == bytes([254, 4, 3, 40, 0]):
            require(j - i == 2, "ambiguous_off_prefix")
        yield (
            first["start_us"],
            rows[stop - 1]["stop_us"],
            first["direction"],
            body,
            sum(body) % 256 == 255,
        )
        i = stop


def analyze(r):
    axes = {sid: {"read_us": [], "replies": [], "issues": []} for sid in IDS}
    broadcasts = []
    active = None
    problems = []
    margin = number(r["relative_error_bound_us"])
    for start, end, direction, body, valid in packets(r):
        sid, _, code, *data = body[:-1]
        if not broadcasts:
            require(
                direction == "tx" and valid and body[:-1] == bytes([254, 4, 3, 40, 0]),
                "missing_initial_off",
            )
        if direction == "tx":
            active = None
            require(valid, "corrupt_request")
            if body[:-1] == bytes([254, 4, 3, 40, 0]):
                broadcasts.append(start)
            elif sid in axes and code == 2 and data == [40, 1]:
                axes[sid]["read_us"].append(start)
                active = (sid, end)
            elif sid == 254 and code == 130 and data == [56, 10, *IDS]:
                active = ("state", end)
            elif sid in axes and code == 2 and data in ([42, 2], [50, 2]):
                active = ("pair", end, sid)
            elif sid in axes and code == 3 and len(data) == 3 and data[0] == 50:
                active = ("gain", end, sid)
            else:
                problems.append(["unexpected_command", start])
            continue
        if sid not in axes:
            problems.append(["unknown_source", start])
            continue
        axis = axes[sid]
        issues = axis["issues"]
        if not valid or code:
            issues.append(["checksum" if not valid else "status", start, code])
        if active and start <= active[1] + margin:
            issues.append(["uncertain_order", start])
        if len(data) == 1:
            axis["replies"].append([start, data[0], valid, code])
            if not active or active[0] != sid:
                issues.append(["unmatched", start])
        elif not active or not (
            active[0] == "state"
            and len(data) == 10
            or active[0] in ("gain", "pair")
            and sid == active[2]
            and len(data) == (0 if active[0] == "gain" else 2)
        ):
            issues.append(["unexpected_reply", start])
    for axis in axes.values():
        vals = [v for _, v, good, status in axis["replies"] if good and not status]
        if len(set(vals)) > 1:
            result = "conflict"
        elif axis["issues"]:
            result = "anomaly"
        elif not vals:
            result = "missing"
        elif vals[0] != 0:
            result = "nonzero"
        elif len(vals) > 1 or len(axis["read_us"]) != 1:
            result = "multiple"
        else:
            result = "single_zero"
        axis["observation"] = result
    return {
        "axes": axes,
        "observations": dict(Counter(axis["observation"] for axis in axes.values())),
        "off_us": broadcasts,
        "problems": problems,
        "kind": r["kind"],
        "capture": r["capture"],
        "epoch": r["epoch"],
        "window_seq": r["window_seq"],
        "stop_us": r["stop_us"],
        "relative_error_bound_us": margin,
    }


def review(record):
    out = {
        "scope": "observed_bytes_only",
        "physical_output": "unknown",
        "request_ownership": "unknown",
        "hardware_clearance": False,
    }
    try:
        out.update(analyze(record))
    except (KeyError, TypeError, IndexError, ValueError) as exc:
        out["invalid"] = (
            str(exc) if isinstance(exc, ValueError) else "incomplete_record"
        )
    return out


if __name__ == "__main__":
    raw = Path(sys.argv[1]).read_bytes()
    report = review(json.loads(raw))
    report["sha256"] = hashlib.sha256(raw).hexdigest()
    print(json.dumps(report, indent=2))
    sys.exit(int("invalid" in report))
