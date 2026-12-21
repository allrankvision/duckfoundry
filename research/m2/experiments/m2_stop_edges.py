"""Offline review of one independent transition recorder CSV and metadata.

Rows are the initial state, every digital transition (including glitches),
and a final sample. Use an external monotonic clock, never a stalled MCU's.
The fault marker rises once and stays high. Progress toggles at each control
completion. TX is the raw transmit line. Each axis needs a separate measured
output-enable indication, not a request bit, bus reply or position estimate.
Support is a separate observed input. Unknown inputs are '?'. Inspectability
depends on the recorder and its provenance, which software cannot establish.
"""

import argparse
import csv
import hashlib
import io
import json
from pathlib import Path

if __package__:
    from .m2_off_wire import IDS, number, require
else:
    from m2_off_wire import IDS, number, require

HEADER = [
    "index",
    "us",
    "trigger",
    "progress",
    "tx",
    "support",
    *[f"output_{i}" for i in IDS],
]
DWELL_US = 3_000_000


SUPPLIES = {
    "V1.1": ["supply_P1", "supply_P2", "supply_P3"],
    "pre-V1.1": ["supply_U3", "supply_U4", "supply_U5"],
}


def _parse(raw, meta, extra=()):
    require(meta["kind"] in ("synthetic", "external_edges"), "source")
    require(meta["clock"] == "observer_us", "clock")
    for field in (
        "capture",
        "trigger_evidence",
        "channel_map",
        "calibration",
        "tail_evidence",
    ):
        require(type(meta[field]) is str and meta[field].strip(), field)
    require(
        meta["complete"] is True and number(meta["lost_edges"]) == 0, "capture_loss"
    )
    require(hashlib.sha256(raw).hexdigest() == meta["sha256"], "changed_csv")
    reader = csv.reader(io.StringIO(raw.decode("ascii")), strict=True)
    header = [*HEADER, *extra]
    if "rx_mode" in meta:
        require(not extra, "unexpected_rx")
        require(meta["rx_mode"] == "reply_only", "invalid_rx_mode")
        header = [*HEADER, "reply_rx"]
    require(next(reader, []) == header, "columns")
    last = -1
    count = 0
    for row in reader:
        require(
            len(row) == len(header) and row[0] == str(count) and row[1].isdecimal(),
            "row",
        )
        t = int(row[1])
        require(
            t > last
            and row[2] in ("0", "1")
            and all(x in ("0", "1", "?") for x in row[3:]),
            "edge",
        )
        yield t, row[2] == "1", row[3:]
        last = t
        count += 1
    require(
        count >= 3 and count == number(meta["rows"]) and last == number(meta["end_us"]),
        "tail",
    )


def _channel(initial):
    return {
        "initial": initial,
        "unknown": initial == "?",
        "rises": 0,
        "falls": 0,
        "last_change_us": None,
    }


def analyze(raw, meta, *, supply=False):
    # Bound for any difference between two recorder timestamps, including drift.
    error = number(meta["relative_error_bound_us"])
    trigger = None
    prev = None
    extra = []
    if supply:
        extra = SUPPLIES[meta["board"]]
        for field in ("board_evidence", "supply_calibration", "fault_evidence"):
            require(type(meta[field]) is str and meta[field].strip(), field)
    width = len(HEADER) - 3 + len(extra)
    latest_change = [None] * width
    active = [False, False]
    for t, marked, values in _parse(raw, meta, extra):
        values = values[:width]  # Optional RX is checked by m2_stop_join.
        if prev is None:
            require(not marked, "no_pretrigger")
            start = t
        if prev is not None and not marked:
            for i, (a, b) in enumerate(zip(prev, values, strict=True)):
                if a != b:
                    latest_change[i] = t
                    if i < 2:
                        active[i] = "?" not in (a, b)
        if trigger is None and marked:
            trigger = t
            require(t - start > error, "short_pretrigger")
            # A transition just before the marker may belong to the
            # observed window. Do not assume a clean starting state.
            channels = [
                _channel("?" if ts is not None and t - ts <= error else x)
                for ts, x in zip(latest_change, prev, strict=True)
            ]
        if trigger is not None:
            require(marked, "trigger_reset")
            for ch, a, b in zip(channels, prev, values, strict=True):
                if b == "?":
                    ch["unknown"] = True
                if a == b:
                    continue
                ch["last_change_us"] = t - trigger
                if "?" not in (a, b):
                    ch["rises" if b == "1" else "falls"] += 1
        prev = values
    require(trigger is not None and t - trigger > error, "trigger_or_tail")
    progress, tx, support, *axes = channels
    for ch in (progress, tx):
        last = ch["last_change_us"]
        ch["quiet_tail_min_us"] = (
            None if ch["unknown"] else max(0, t - trigger - (last or 0) - error)
        )
    for ch in axes:
        if ch["unknown"]:
            state = "unknown"
        elif ch["rises"]:
            state = "reactivated" if ch["initial"] == "1" else "activated"
        elif ch["initial"] == "0":
            state = "already_low"
        elif not ch["falls"]:
            state = "still_high"
        else:
            dt = ch["last_change_us"]
            ch["delay_bounds_us"] = [dt - error, dt + error]
            state = "fell" if dt > error else "order_uncertain"
        ch["state"] = state
    rails = axes[len(IDS) :]
    axes = axes[: len(IDS)]
    joint = _joint(axes, t - trigger, error)
    details = {}
    if supply:
        blockers = []
        for name, ch, seen in zip(
            ("progress", "tx"), (progress, tx), active, strict=True
        ):
            if not seen:
                blockers.append(name + "_no_prior_edge")
            if ch["unknown"] or ch["last_change_us"] is not None:
                blockers.append(name + "_not_quiet")
        if tx["initial"] != "1":
            blockers.append("tx_not_idle_high")
        if support["initial"] != "1" or support["unknown"] or support["falls"]:
            blockers.append("support")
        rail_joint = _joint(rails, t - trigger, error)
        for name, group in (("supply", rail_joint), ("output", joint)):
            if group is None or group["low_tail_min_us"] < DWELL_US:
                blockers.append(name + "_fall_or_dwell")
        details = {
            "board": meta["board"],
            "supplies": dict(zip(extra, rails, strict=True)),
            "supply_joint": rail_joint,
            "blockers": blockers,
            "silent_cut_pattern": not blockers,
        }
    return {
        **details,
        "capture": meta["capture"],
        "kind": meta["kind"],
        "csv_sha256": meta["sha256"],
        "clock": meta["clock"],
        "relative_error_bound_us": error,
        "trigger_us": trigger,
        "end_us": t,
        "progress": progress,
        "tx": tx,
        "support": support,
        "axes": dict(zip(IDS, axes, strict=True)),
        "joint": joint,
        "support_high_throughout": support["initial"] == "1"
        and not support["unknown"]
        and not support["falls"],
        "all_fell_and_low_3s": joint is not None
        and joint["low_tail_min_us"] >= DWELL_US,
    }


def _joint(axes, duration, error):
    joint = None
    if all(ch["state"] == "fell" for ch in axes):
        last = max(ch["last_change_us"] for ch in axes)
        joint = {
            "last_fall_bounds_us": [last - error, last + error],
            "low_tail_min_us": max(0, duration - last - error),
        }
    return joint


def review(raw, meta, *, supply=False):
    result = {
        "scope": "recorded_edges_only",
        "hardware_clearance": False,
        "physical_release_verified": False,
        "independent_stop_verified": False,
    }
    try:
        result.update(analyze(raw, meta, supply=supply))
    except (KeyError, ValueError, TypeError, csv.Error) as exc:
        result["invalid"] = str(exc)
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("csv", type=Path)
    parser.add_argument("metadata", type=Path)
    parser.add_argument(
        "--supply", action="store_true", help="Review external supply interruption only"
    )
    args = parser.parse_args()
    report = review(
        args.csv.read_bytes(), json.loads(args.metadata.read_text()), supply=args.supply
    )
    print(json.dumps(report, indent=2))
    raise SystemExit(int("invalid" in report or bool(report.get("blockers"))))
