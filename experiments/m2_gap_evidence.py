"""Match one missing unloaded host report to independent v4 delivery counters.

Reports are cached. Require the missing sequence strictly inside both ranges.
Even a matched rejection contains no sample and cannot prove servo status.
"""

from m2_live_health import packet

U32 = 1 << 32


def _check(ok):
    if not ok:
        raise ValueError("ambiguous_delivery_evidence")


def _u(x):
    return type(x) is int and 0 <= x < U32


def _between(a, x, b):
    return (
        all(_u(n) for n in (a, x, b)) and 0 < (x - a) % U32 < (b - a) % U32 < U32 // 2
    )


def match(before, after):
    """Raise on missing identity, multiple losses, inconsistent counters or resets."""
    try:
        states = [s["end"] for s in (before, after)]
        frames = [packet(s["last"]) for s in (before, after)]
        return correlate(states, frames)
    except (
        KeyError,
        ValueError,
        IndexError,
        AttributeError,
        TypeError,
        OverflowError,
    ) as exc:
        raise ValueError("ambiguous_delivery_evidence") from exc


def correlate(states, frames):
    a, b = states
    left, right = frames
    raw = [s["raw"] for s in states]
    keys = []
    for s, r, f in zip(states, raw, frames, strict=True):
        m = r["mcu_runtime"]
        session = s["setup"]["session"]
        edge = s["setup"]["events"][-1]
        _check(
            isinstance(session, str)
            and session.strip()
            and _u(m["bridge_ready_us"])
            and m["bridge_ready_us"] > 0
            and _u(edge["epoch"])
            and _u(edge["seq"])
            and edge["seq"] == r["mcu_seq"]
            and r["mode"] == "shadow"
            and r["enabled"] is False
            and r["arming"] is False
            and f["version"] == 4
            and _u(f["seq"])
            and _u(r["mcu_seq"])
            and (r["mcu_seq"] - f["seq"]) % U32 < U32 // 2
            and _u(m["servo_writes"])
            and m["servo_writes"] == 0
        )
        keys.append((session, m["bridge_ready_us"], edge["epoch"]))
    _check(keys[0] == keys[1])
    for key in ("bad_frames", "mcu_report_drops", "mcu_overruns", "sequence_gaps"):
        x, y = [r[key] for r in raw]
        _check(_u(x) and _u(y) and y - x == int(key == "sequence_gaps"))
    (gap,) = b["recent_gaps"]
    epoch = gap["epoch"]
    _check(
        a["recent_gaps"] == []
        and _u(epoch)
        and epoch == keys[0][2]
        and _u(gap["missing"])
        and gap["missing"] == 1
        and all(
            _u(gap[k]) for k in ("before", "after", "host_delta_us", "sample_delta_us")
        )
        and 0 < gap["host_delta_us"]
        and 0 < gap["sample_delta_us"]
        and (gap["after"] - gap["before"]) % U32 == 2
        and isinstance(gap["powered"], list)
        and len(gap["powered"]) == 2
        and all(v is False for v in gap["powered"])
    )
    q = right["delivery"]["last_rejected"]
    _check(
        _between(left["seq"], q, right["seq"])
        and _between(raw[0]["mcu_seq"], q, raw[1]["mcu_seq"])
        and q == (gap["before"] + 1) % U32
    )
    counts = {}
    for key in (
        "skipped",
        "offline",
        "rejected",
        "write_lock",
        "link_lock",
        "capacity",
        "session",
        "short_write",
        "attempted",
        "recovered",
    ):
        x, y = [r["delivery"][key] for r in frames]
        _check(_u(x) and _u(y) and x <= y)
        counts[key] = y - x
    _check(
        counts["rejected"] == 1
        and counts["capacity"] == counts["attempted"] == counts["recovered"] + 1
        and not any(
            counts[k]
            for k in (
                "skipped",
                "offline",
                "write_lock",
                "link_lock",
                "session",
                "short_write",
            )
        )
    )
    return {
        "matched_one_missing_report": True,
        "adjacent_reports_unpowered": True,
        "delta": counts,
        "sample_interval_us": gap["sample_delta_us"],
        "host_interval_us": gap["host_delta_us"],
        "retry_failure_reason": None,
        "missing_servo_status": None,
        "hardware_clearance": False,
        "real_acceptance": False,
    }
