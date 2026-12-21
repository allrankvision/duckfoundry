"""Verify frozen M2T1 host records against M2L1/M2D1. No device access.

RX and TX times on Linux are compared only to each other. sample_us and
command_age_us stay on the MCU clock. Idle records never qualify an action.
"""

import argparse
import hashlib
import json
from collections import namedtuple
from itertools import pairwise
from pathlib import Path

from m2_probe_report import decode, decode_drops
from m2_shadow_tape import GC, PAGE, RX, TX

U32 = 1 << 32
Receive = namedtuple(
    "Receive",
    "seq sample imu command age period work flags mask overrun dropped invalid checksum length position errors rx_ns ns",
)
Send = namedtuple("Send", "seq source sample mode missed begin end")
Collection = namedtuple("Collection", "generation begin end")


def require(ok, message):
    if not ok:
        raise ValueError(message)


def dist(values):
    """Nearest-rank microseconds, including pauses. No resampling."""
    a = sorted(values)
    if not a:
        return None
    return {f"p{q}": a[(len(a) * q - 1) // 100] for q in (50, 95, 99, 100)}


def unpack(folder):
    info = json.loads((folder / "info.json").read_bytes())
    require(
        info["format"] == "M2T1"
        and info["error"] == 0
        and info["page"] == PAGE
        and len(info["bytes"]) == len(info["sha256"]) == 3,
        "incomplete M2T1 recording",
    )
    result = []
    for i, (fmt, kind, maximum) in enumerate(
        ((RX, Receive, 190000), (TX, Send, 96000), (GC, Collection, 20000))
    ):
        path = folder / f"tape{i}.bin"
        require(
            path.stat().st_size == info["bytes"][i] <= maximum * fmt.size
            and info["bytes"][i] % fmt.size == 0,
            "tape length",
        )
        blob = path.read_bytes()
        require(hashlib.sha256(blob).hexdigest() == info["sha256"][i], "tape hash")
        result.append([kind(*row) for row in fmt.iter_unpack(blob)])
    return result


def analyze(rx, tx, gc, first, last):
    require(
        0 < first < last
        and rx
        and tx
        and rx[0].seq < first
        and rx[-1].seq > last
        and tx[0].source < first
        and tx[-1].source > last,
        "missing edge guard samples",
    )
    require(
        all(
            b.seq > a.seq
            and 0 < (b.sample - a.sample) % U32 < 2**31
            and b.rx_ns > a.rx_ns
            and (b.command - a.command) % U32 < 2**31
            for a, b in pairwise(rx)
        ),
        "reset or reversed feedback",
    )
    require(all(0 < a.rx_ns <= a.ns for a in rx), "invalid host receive time")
    require(
        all(
            (b.seq - a.seq) % U32 == 1 and a.end <= b.begin and a.missed <= b.missed
            for a, b in pairwise(tx)
        )
        and all(0 < t.begin <= t.end for t in tx),
        "dispatch sequence or clock error",
    )
    require(
        all(0 < g.begin <= g.end and 0 <= g.generation <= 2 for g in gc),
        "collection clock error",
    )
    frames = {a.seq: a for a in rx}
    cmds = {a.seq: a for a in tx}
    require(len(cmds) == len(tx), "ambiguous dispatch")
    active = [a for a in rx if first <= a.seq <= last]
    sent = [a for a in tx if first <= a.source <= last]
    require(len(active) >= 2 and len(sent) >= 2, "empty measurement")
    require(
        all(
            t.source in frames
            and frames[t.source].sample == t.sample
            and frames[t.source].rx_ns <= t.begin
            for t in sent
        ),
        "unmatched input to dispatch",
    )
    require(
        all(
            a.command in cmds
            and cmds[a.command].source <= a.seq
            and (a.sample - cmds[a.command].sample) % U32 < 2**31
            for a in active
        ),
        "unmatched command echo",
    )
    holes = []
    for a, b in pairwise(rx):
        lo, hi = max(first, a.seq + 1), min(last, b.seq - 1)
        if lo <= hi:
            holes.append([lo, hi])
    issues = []

    def mark(test, key):
        if test:
            issues.append(key)

    mark(holes, "missing_state")
    mark(
        any(
            a.flags != 0xE1
            or a.mask != 32767
            or a.checksum
            or a.length
            or a.position
            or a.errors
            for a in active
        ),
        "non_idle_or_invalid_state",
    )
    mark(
        any(t.mode != 0 for t in sent)
        or any(cmds[a.command].mode != 0 for a in active),
        "unexpected_command",
    )
    mark(
        any(
            (a.overrun, a.dropped, a.invalid)
            != (active[0].overrun, active[0].dropped, active[0].invalid)
            for a in active
        ),
        "changed_feedback_counters",
    )
    mark(
        any(
            (a.sample - a.imu) % U32 > 20000
            or not 0 < a.period <= 20000
            or not 0 < a.work <= 20000
            for a in active
        ),
        "local_timing",
    )
    misses = sent[-1].missed - sent[0].missed
    mark(misses, "missed_dispatch_slots")
    host = [(b.rx_ns - a.rx_ns) // 1000 for a, b in pairwise(active)]
    intervals = [(b.begin - a.begin) // 1000 for a, b in pairwise(sent)]
    sample = [(b.sample - a.sample) % U32 for a, b in pairwise(active)]
    current = [(a.sample - cmds[a.command].sample) % U32 for a in active]
    prior = [
        (b.sample - cmds[a.command].sample) % U32
        for a, b in pairwise(active)
        if b.seq == a.seq + 1
    ]
    cpu = [(t.end - t.begin) // 1000 for t in sent]
    old = [(t.begin - frames[t.source].rx_ns) // 1000 for t in sent]
    mark(max(host) >= 75000 or max(intervals) >= 75000, "host_pause")
    mark(
        max(current) >= 75000
        or any(a.age >= 75000 for a in active)
        or (prior and max(prior) >= 75000),
        "observed_expiry",
    )
    changes = [
        (t.seq, t.source, t.missed - s.missed, (t.begin - s.begin) // 1000)
        for s, t in pairwise(sent)
        if t.missed > s.missed
    ]
    echoes = [
        (a.command, b.command, a.seq, b.seq)
        for a, b in pairwise(active)
        if (b.command - a.command) % U32 > 1
    ]
    mark(echoes, "echo_skip")
    matched = [g for g in gc if g.begin < active[-1].rx_ns and g.end >= active[0].rx_ns]
    stalls = []
    for a, b in pairwise(active):
        if b.rx_ns - a.rx_ns >= 75000000:
            stalls.append(
                {
                    "before": a.seq,
                    "after": b.seq,
                    "rx_gap_us": (b.rx_ns - a.rx_ns) // 1000,
                    "mcu_span_us": (b.sample - a.sample) % U32,
                    "collections": [
                        (g.generation, (g.end - g.begin) // 1000)
                        for g in matched
                        if g.begin < b.rx_ns and g.end > a.rx_ns
                    ],
                }
            )
    return {
        "first_seq": first,
        "last_seq": last,
        "received": len(active),
        "sent_by_source": len(sent),
        "missing": sum(b - a + 1 for a, b in holes),
        "holes": holes,
        # M2D1 closes before publishing the final control sample.
        "missing_in_report_interval": sum(min(b, last - 1) - a + 1 for a, b in holes),
        "first_echo": active[0].command,
        "last_echo": active[-1].command,
        "echo_skips": echoes,
        "missed": misses,
        "miss_events": changes,
        "host_pauses": stalls,
        "timing_us": {
            "host_receive": dist(host),
            "host_dispatch": dist(intervals),
            "feedback_to_dispatch": dist(old),
            "dispatch_work": dist(cpu),
            "host_handler": dist((a.ns - a.rx_ns) // 1000 for a in active),
            "mcu_observed_sample_span": dist(sample),
            "mcu_period": dist(a.period for a in active),
            "mcu_work": dist(a.work for a in active),
            "mcu_imu_age": dist((a.sample - a.imu) % U32 for a in active),
            "mcu_command_age": dist(a.age for a in active),
            "mcu_current_source": dist(current),
            "mcu_previous_source_adjacent": dist(prior),
            "gc": dist((g.end - g.begin) // 1000 for g in matched),
        },
        "gc_calls": len(matched),
        "blockers": issues,
        "hardware_clearance": False,
    }


def review(folder):
    summary = json.loads((folder / "summary.json").read_bytes())
    words = summary["words"]
    main = decode(words)
    require(main == summary["report"], "different primary report")
    drops = None
    detail = folder / "detail.json"
    if detail.exists():
        full = json.loads(detail.read_bytes())
        require(
            words == full["words"] and main == full["report"],
            "different probe snapshots",
        )
        if "detail_error" not in full:
            drops = decode_drops(full["drop_words"], words)
            require(drops == full["drops"], "different notification counts")
    c = main["counters"]
    timing = analyze(*unpack(folder), c["first_seq"], c["last_seq"])
    reasons = main["blockers"] + timing["blockers"]
    if drops is None:
        reasons.append("unverified_notification_detail")
    elif drops["primary"] != timing["missing_in_report_interval"]:
        reasons.append("delivery_mismatch")
    if timing["received"] + timing["missing"] != c["ticks"]:
        reasons.append("frame_coverage")
    if timing["last_echo"] != c["last_cmd"] and not any(
        end == c["last_seq"] for _, end in timing["holes"]
    ):
        reasons.append("echo_mismatch")
    return {
        "probe": main,
        "drops": drops,
        "timing": timing,
        "blockers": sorted(set(reasons)),
        "hardware_clearance": False,
    }


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("folder", type=Path)
    result = review(ap.parse_args().folder)
    print(json.dumps(result, indent=2, allow_nan=False))
    raise SystemExit(int(bool(result["blockers"])))
