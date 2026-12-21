"""Review archived stock DISARM tails. No network. Never grants clearance.

The tail ends at the snapshot, before JSON serialization. Separate the segment
before the first export from intervals that include the previous export. Report
their union too, so slow responses cannot disappear at the split points.
"""

import argparse
import json
from itertools import pairwise
from pathlib import Path

if __package__:
    from .m2_stock_status import IDS, inspect_status, number
else:
    from m2_stock_status import IDS, inspect_status, number

MOD = 2**32
LIMIT_US = 75000


def require(valid, why):
    if not valid:
        raise ValueError(why)


def word(x):
    return type(x) is int and 0 <= x < MOD


def check_events(events):
    require(len(events) >= 2, "not enough feedback")
    for r in events:
        require(
            r["kind"] == "feedback"
            and r["enabled"] is False
            and r["mask"] == 32767
            and r["imu_ok"] is True
            and r["watchdog"] is False
            and r["servo_errors"] == [0] * 15
            and len(r["angles"]) == len(IDS)
            and all(number(v) for v in r["angles"])
            and (r["sample_us"] - r["imu_us"]) % MOD < LIMIT_US
            and all(
                len(r[k]) == 3 and all(number(v) for v in r[k])
                for k in ("imu_acc_ms2", "imu_gyro_dps", "fused_gravity")
            )
            and all(word(r[k]) for k in ("seq", "command_seq", "sample_us", "imu_us"))
            and type(r["rx_ns"]) is int
            and type(r["ns"]) is int
            and 0 < r["rx_ns"] <= r["ns"],
            "invalid feedback",
        )
    for a, b in pairwise(events):
        require(
            a["epoch"] == b["epoch"]
            and (b["seq"] - a["seq"]) % MOD == 1
            and 0 < (b["sample_us"] - a["sample_us"]) % MOD < LIMIT_US
            and (b["imu_us"] - a["imu_us"]) % MOD < MOD // 2
            and (b["command_seq"] - a["command_seq"]) % MOD < MOD // 2
            and b["rx_ns"] > a["rx_ns"]
            and b["ns"] >= a["ns"],
            "discontinuity",
        )
        if a["imu_us"] == b["imu_us"]:
            require(
                all(
                    a[k] == b[k]
                    for k in ("imu_acc_ms2", "imu_gyro_dps", "fused_gravity")
                ),
                "inconsistent IMU sample",
            )


def interval(rows):
    check_events(rows)
    first = rows[0]
    held = 0
    longest = 0
    echoes = []
    intervals = []
    gaps = []
    for a, b in pairwise(rows):
        dt = (b["sample_us"] - a["sample_us"]) % MOD
        rx = b["rx_ns"] - a["rx_ns"]
        intervals.append((dt, rx, b["seq"]))
        if rx >= LIMIT_US * 1000:
            # Both timestamps are in the Linux process. The first term includes
            # lock contention AND other work. Keep the residual signed if two
            # callbacks overlap, never equate it to time spent in transit.
            gaps.append(
                {
                    "seq": b["seq"],
                    "gap_ns": rx,
                    "sample_delta_us": dt,
                    "prior_callback_to_record_ns": a["ns"] - a["rx_ns"],
                    "after_prior_record_ns": b["rx_ns"] - a["ns"],
                }
            )
        if a["command_seq"] != b["command_seq"]:
            held = 0
            first = b
        else:
            held += dt
            longest = max(longest, held)
            if held >= LIMIT_US:
                if held - dt < LIMIT_US:
                    echoes.append(
                        {"first": first["seq"], "command_seq": first["command_seq"]}
                    )
                echoes[-1].update(last=b["seq"], span_us=held)
    return {
        "first": rows[0]["seq"],
        "last": rows[-1]["seq"],
        "intervals": len(intervals),
        "duration_us": sum(t for t, _, _ in intervals),
        "max_sample_us": max(t for t, _, _ in intervals),
        "max_callback_gap_ns": max(n for _, n, _ in intervals),
        "max_record_gap_ns": max(b["ns"] - a["ns"] for a, b in pairwise(rows)),
        "callback_gaps": gaps,
        "max_callback_to_record_ns": max(r["ns"] - r["rx_ns"] for r in rows),
        "max_echo_us": longest,
        "echoes_ge_limit": echoes,
        "imu_reuse": sum(a["imu_us"] == b["imu_us"] for a, b in pairwise(rows)),
        "max_imu_to_sample_us": max((r["sample_us"] - r["imu_us"]) % MOD for r in rows),
        "joints_changed": sum(
            min(col) != max(col)
            for col in zip(*(r["angles"] for r in rows), strict=True)
        ),
    }


def review(before, windows, after):
    require(windows, "missing tail")
    origin = before["setup"]
    require(origin["session"] and origin["motor_ids"] == list(IDS), "identity")
    all_rows = []
    split = []
    snapshots = [before, *windows, after]
    for i, snap in enumerate(snapshots):
        status = snap["raw"]
        require(not inspect_status(status)["blockers"], "invalid stock status")
        view = snap["setup"]
        rows = view["events"]
        require(
            view["session"] == origin["session"]
            and view["motor_ids"] == origin["motor_ids"]
            and status["imu_calibration"] == before["raw"]["imu_calibration"]
            and status["deployment"] == before["raw"]["deployment"]
            and status["mcu_runtime"]["bridge_ready_us"]
            == before["raw"]["mcu_runtime"]["bridge_ready_us"],
            "changed session",
        )
        check_events(rows)
        require(
            rows[0]["epoch"] == origin["events"][0]["epoch"]
            and all(
                rows[-1][key] == status[name]
                for key, name in (
                    ("seq", "mcu_seq"),
                    ("command_seq", "mcu_command_seq"),
                    ("imu_us", "bench_imu_us"),
                    ("angles", "angles"),
                )
            ),
            "wrong endpoint",
        )
        if i == 0:
            all_rows.extend(rows)
            start = len(rows) - 1
            continue
        prior = snapshots[i - 1]["raw"]
        counters = {
            k: status[k] - prior[k]
            for k in (
                "loop_missed",
                "sequence_gaps",
                "mcu_report_drops",
                "bad_frames",
                "mcu_overruns",
            )
        }
        require(
            min(counters.values()) >= 0 and status["uptime_s"] > prior["uptime_s"],
            "counter reset",
        )
        if i == len(snapshots) - 1:
            require(
                0 < (status["mcu_seq"] - prior["mcu_seq"]) % MOD < MOD // 2,
                "post order",
            )
            break
        anchors = [j for j, r in enumerate(rows) if r["seq"] == prior["mcu_seq"]]
        require(len(anchors) == 1 and anchors[0] < len(rows) - 1, "missing overlap")
        stop = anchors[0] + 1
        overlap = min(len(all_rows), stop)
        require(
            all_rows[-overlap:] == rows[stop - overlap : stop], "conflicting overlap"
        )
        split.append(
            {
                "prior_exports": i - 1,
                "overlap": overlap,
                **interval(rows[stop - 1 :]),
                "counters": counters,
            }
        )
        all_rows.extend(rows[stop:])
    return {
        "hardware_clearance": False,
        "segments": split,
        "combined": interval(all_rows[start:]),
        "after_final_snapshot": counters,
    }


def rolling(snap, known):
    """Stock controller.py uses the last 1000 successive rx deltas, in ms."""
    raw = snap["raw"]
    stats = raw["receive_interval_ms"]
    require(
        all(number(stats[k]) and stats[k] > 0 for k in ("mean", "max", "p99"))
        and stats["max"] >= max(stats["p99"], stats["mean"]),
        "invalid rolling stats",
    )
    last = raw["mcu_seq"]
    seqs = [(last - i) % MOD for i in range(1000, -1, -1)]
    require(seqs[0] in known and last in known, "rolling coverage")
    # Subtracting rounded endpoints costs up to one ns. Allow one more
    # for floating point time conversion and accumulation.
    span = known[last]["rx_ns"] - known[seqs[0]]["rx_ns"]
    require(abs(span - stats["mean"] * 1e9) <= 2, "rolling span mismatch")
    deltas = sorted(
        known[b]["rx_ns"] - known[a]["rx_ns"]
        for a, b in pairwise(seqs)
        if a in known and b in known
    )
    peak = round(stats["max"] * 1e6)
    p99 = round(stats["p99"] * 1e6)
    require(deltas and deltas[-1] <= peak + 2, "rolling maximum mismatch")
    missing = 1000 - len(deltas)
    require(
        (missing > 990 or deltas[990 - missing] <= p99 + 2)
        and (len(deltas) <= 990 or p99 <= deltas[990] + 2),
        "rolling percentile mismatch",
    )
    if not missing:
        require(abs(deltas[-1] - peak) <= 2, "rolling maximum mismatch")
    return peak


def recovery(before, windows, start, end):
    """Partition post-export counters without treating absent rows as lost packets."""
    first = review(before, windows, start)["after_final_snapshot"]
    total = review(before, windows, end)["after_final_snapshot"]
    anchor = windows[-1]
    known = {r["seq"]: r for r in anchor["setup"]["events"]}
    require(len(known) >= 1001, "short final tail")
    prior_peak = rolling(anchor, known)
    parts = []
    for a, b, counters in (
        (anchor, start, first),
        (start, end, {k: v - first[k] for k, v in total.items()}),
    ):
        prev = a["raw"]
        raw = b["raw"]
        n = (raw["mcu_seq"] - prev["mcu_seq"]) % MOD
        require(
            0 < n <= 1000
            and raw["uptime_s"] > prev["uptime_s"]
            and min(counters.values()) >= 0,
            "post order",
        )
        require(
            all(
                type(s[k]) is int and s[k] >= 0
                for s in (prev, raw)
                for k in (*counters, "received")
            )
            and raw["received"] - prev["received"] == n
            and not counters["sequence_gaps"],
            "post continuity",
        )
        rows = b["setup"]["events"]
        for r in rows:
            require(
                r["seq"] not in known or known[r["seq"]] == r,
                "conflicting post overlap",
            )
        covered = rows[-n:]
        left = a["setup"]["events"][-1]
        right = covered[0]
        require(
            left["rx_ns"] < right["rx_ns"]
            and left["ns"] <= right["ns"]
            and (right["command_seq"] - left["command_seq"]) % MOD < MOD // 2,
            "post clocks",
        )
        skipped = n - len(covered)
        if not skipped:
            covered = [left, *covered]
        known.update((r["seq"], r) for r in rows)
        peak = rolling(b, known)
        visible = interval(covered)
        # A strict increase cannot come from an older interval still
        # in the deque. Unchanged maxima do not prove a quiet window.
        unseen = None
        if peak > prior_peak + 2 and peak > visible["max_callback_gap_ns"] + 2:
            require(
                skipped and right["rx_ns"] - left["rx_ns"] >= peak - 2,
                "peak cannot fit",
            )
            unseen = {
                "from_seq": left["seq"],
                "to_seq": right["seq"],
                "intervals": skipped + 1,
            }
        parts.append(
            {
                "from_seq": prev["mcu_seq"],
                "to_seq": raw["mcu_seq"],
                "counters": counters,
                "unarchived_frames": skipped,
                "visible": visible,
                "rolling_max_ns": peak,
                "new_peak_in_unarchived_span": unseen,
            }
        )
        prior_peak = peak
    return parts


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    root = parser.parse_args().directory
    before = json.loads((root / "before.json").read_bytes())
    after = json.loads((root / "after.json").read_bytes())
    windows = [
        json.loads(line) for line in (root / "windows.jsonl").read_text().splitlines()
    ]
    require(
        before["result"]["blockers"] == after["result"]["blockers"] == [],
        "health review",
    )
    result = review(before["end"], windows, after["end"])
    if "start" in after:
        result["post_checks"] = recovery(
            before["end"], windows, after["start"], after["end"]
        )
    print(json.dumps(result, indent=2, allow_nan=False))


if __name__ == "__main__":
    main()
