"""Recheck bounded export lifetime, command picks and independent software replay."""

import json
import os
import re
import sys
import tempfile
from collections import Counter
from pathlib import Path

import m2_bounded_export as ipc
import m2_export_exit as gate
import m2_live_export as live
import m2_ring_review as ring
from m2_export_fault import ORDER
from m2_live_export_review import picks
from m2_luwu_concurrent import check

FAULTS = {
    "blocked": "timeout",
    "eof": "closed",
    "slow": "timeout",
    "cancel": "cancelled",
}


def withhold(rows, start):
    """Extra counterfactual, discard new intent for 100 ms, keep every gate tick."""
    return [
        (tick, at, 0, 0) if start <= at < start + 100000 else (tick, at, n, src)
        for tick, at, n, src in rows
    ]


def verify_reads(data, mode):
    log = data["storage_probe"]["fault"]
    reads = log["reads"]
    check(
        mode in ORDER and log["mode"] == mode and len(reads) == live.REQUESTS, "trial"
    )
    check(
        log["tid"] > 0
        and log["tid"] not in set(data["roles"].values()) | set(data["rx"][0][6:9:2]),
        "reader role",
    )
    check(isinstance(log["returncode"], int), "unreaped")
    zero = data["takes"][live.FIRST - 1][1]
    last = number = 0
    fault = None
    for i, r in enumerate(reads):
        due = zero + (i * live.INTERVAL + 2) * live.stream.NS + (i % 4) * 2000000
        start, end = r["start"], r["done"]
        check(
            r["due"] == due
            and last <= due <= start <= end < data["takes"][-1][1]
            and r["reader_cpu"] >= 0,
            "timing",
        )
        last = end
        status = r["status"]
        if mode == "idle" or fault is not None:
            check(
                status == ("idle" if mode == "idle" else "retired")
                and "locked" not in r
                and "number" not in r
                and "size" not in r,
                "unexpected retry",
            )
            continue
        if status == "contended":
            check("locked" not in r and "number" not in r, "unexpected lock")
            continue
        number += 1
        check(
            r["number"] == number
            and 0 < r["input_bytes"] <= live.MAX
            and start <= r["locked"] <= r["copied"] <= end,
            "request",
        )
        if number == ipc.FAULT_AT and mode in FAULTS:
            fault = r
            returned = mode in ("eof", "slow")
            check(
                status == FAULTS[mode]
                and ("header" in r) == returned
                and ("sent" in r) == returned
                and "size" not in r
                and "sha" not in r,
                "wrong failure",
            )
            if status == "timeout":
                check(end - start >= ipc.TIMEOUT_NS, "early timeout")
        else:
            check(
                status in ("ok", "changed")
                and r["copied"] <= r["sent"] <= r["header"] <= end
                and r["child_cpu"] > 0,
                "normal response",
            )
            if status == "ok":
                check(
                    0 < r["size"] <= ipc.MAX_BODY
                    and re.fullmatch("[0-9a-f]{64}", r["sha"]),
                    "body",
                )
    if mode in FAULTS:
        check(
            fault is not None and reads[-1]["status"] == "retired",
            "fault not exercised",
        )
    dup = log["duplicates"]
    check(
        len(dup) == (32 if mode in ("blocked", "slow", "cancel") else 0)
        and all(reason == "busy" and elapsed >= 0 for reason, elapsed in dup),
        "duplicate admitted",
    )
    check((log["cancel_ns"] is not None) == (mode == "cancel"), "cancel")
    return log, fault if fault is not None else reads[ipc.FAULT_AT - 1]


def analyze(path, mode, tree, cases):
    audit = ring.audit(path, "packed", tree)
    data = json.loads((path / "run.json").read_bytes())
    log, at = verify_reads(data, mode)
    ticks = data["takes"]
    fixed = [(s, due, 0) for s, due, _, _ in data["inputs"]]
    commands = data["arrivals"]
    source = {r[1]: (s, t) for r, (s, t, _) in zip(data["rx"], ticks, strict=True)}
    check(len(source) == len(ticks), "source identity")
    actual = picks(ticks, commands, source, False)
    periodic = picks(fixed, commands, source, True)
    check(
        actual["missed"] == audit["late_picks"]
        and (actual["overdue"][0][1] if actual["overdue"] else None)
        == audit["first_expiry"],
        "selection",
    )
    start, end = at["start"], at["done"]
    for key in ("actual", "periodic"):
        rows = gate.inputs(data, key == "periodic")
        cases[mode + "/" + key] = rows
        cases[mode + "/" + key + "/withhold"] = withhold(
            rows, (start - data["inputs"][0][1]) // 1000 + 1
        )
    reads = log["reads"]

    def peak(field):
        return max((r[field] for r in reads if field in r), default=None)

    return {
        "actual": actual,
        "periodic": periodic,
        "dispatch": {
            k: audit[k]
            for k in ("sent", "missed_slot", "overwritten", "pending", "send_gap")
        },
        "during": [
            sum(start <= t < end for _, t, _ in ticks),
            sum(start <= t < end for _, _, t in commands),
        ],
        "later": sum(t >= end for _, _, t in commands),
        "status": dict(Counter(r["status"] for r in reads)),
        "duplicates": len(log["duplicates"]),
        "busy_max_ns": max((delay for _, delay in log["duplicates"]), default=None),
        "cancel_ns": log["cancel_ns"],
        "returncode": log["returncode"],
        "fifth_ns": end - start,
        "ok_max_ns": max(
            (r["done"] - r["start"] for r in reads if r["status"] == "ok"), default=None
        ),
        "copy_max_ns": max(
            (r["copied"] - r["locked"] for r in reads if "copied" in r), default=None
        ),
        "retired_max_ns": max(
            (r["done"] - r["start"] for r in reads if r["status"] == "retired"),
            default=None,
        ),
        "body_max": peak("size"),
        "reader_cpu_max_ns": peak("reader_cpu"),
        "child_cpu_max_ns": peak("child_cpu"),
        "parent_peak": log["peak"],
        "child_boot": log["boot"],
        "child_peak_reported": peak("peak"),
    }


def replay(root, fw):
    tree = live.stream.slot.host_pair()["lite"]
    cases = {}
    trials = {mode: analyze(root / mode, mode, tree, cases) for mode in ORDER}
    with tempfile.TemporaryDirectory() as tmp:
        exe = gate.m2_tail_exit.compile_gate(
            Path(tmp), fw, Path(gate.__file__).with_suffix(".cpp")
        )
        return {
            "trials": trials,
            "gate": gate.run(exe, cases),
            "hardware_clearance": False,
        }


if __name__ == "__main__":
    print(
        json.dumps(
            replay(Path(sys.argv[1]), Path(os.environ["M2_SUPERVISOR_FW"])),
            sort_keys=True,
        )
    )
