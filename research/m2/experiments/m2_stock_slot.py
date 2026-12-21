"""Bound intervals between accepted stock commands, not network latency.

Offline DISARM archive only. MCU source binding is a disk check, not flash
attestation. Require one continuous session and unambiguous increasing IDs.
No inference about packets discarded before the accepted slot writes.
"""

import argparse
import hashlib
import json
from itertools import pairwise
from pathlib import Path

if __package__:
    from .m2_stock_window import LIMIT_US, MOD, check_events, require, review
else:
    from m2_stock_window import LIMIT_US, MOD, check_events, require, review

PINS = {
    "sketch/protocol.h": "9e841b271ed727c951a69cb4503ae0962f655f0cc40fbd1031b1ecd9c0bb918e",
    "sketch/sketch.ino": "30d832dab5e255895c9310d7017d3e2de22116acfce5d5c7870dfabb8c3cbcab",
    "python/controller.py": "d412940009de981a543f94773f2d39b338ea5a78224ee0a1179361ed0e7fc6a2",
    "python/posture_cockpit.py": "8208d30747684b50f202ceab74a6bdc98295f6beca3187a679047ceabcf532fa",
    "python/wire.py": "491168fe497ce11d569d0b5a7f333f2569e00c279ec51ef108c321a57acf965a",
}


def intervals(rows):
    """Bracket successive first echoes using only MCU sample ordering.

    At tick i, T[i] takes and clears pending, then S[i] samples state.
    For a newly echoed command, its slot write W[i] must be later than
    T[i-1] and no later than T[i]. Hence
    S[i-2] <= W[i] <= T[i] <= S[i], and S[i-1] <= T[i].
    Use a microsecond margin on differences, including at clock wrap.
    """
    check_events(rows)
    return _intervals(rows)


def _intervals(rows):
    """Timing only. Caller validates the archive-specific feedback schema."""
    stamps = [0]
    first = []
    seen = {rows[0]["command_seq"]}
    for i, (a, b) in enumerate(pairwise(rows), 1):
        stamps.append(stamps[-1] + (b["sample_us"] - a["sample_us"]) % MOD)
        cmd = b["command_seq"]
        if cmd != a["command_seq"]:
            require(cmd not in seen, "reused command")
            seen.add(cmd)
            first.append(i)
    result = []
    for i, j in pairwise(first):
        if i < 2:
            continue  # No left sample for the first slot write.

        def gap(depth, i=i, j=j):
            return [
                max(0, stamps[j - depth] - stamps[i] - 1),
                stamps[j] - stamps[i - depth] + 1,
            ]

        result.append(
            {
                "commands": [rows[i]["command_seq"], rows[j]["command_seq"]],
                "first_echoes": [rows[i]["seq"], rows[j]["seq"]],
                "last_same_echo": rows[j - 1]["seq"],
                "same_echo_span_us": stamps[j - 1] - stamps[i],
                "first_echo_gap_us": stamps[j] - stamps[i],
                "slot_write_gap_us": gap(2),
                "take_gap_us": gap(1),
            }
        )
    return result


def anchor_candidates(rows, diag):
    """Assume this DISARM was taken once and cites a source in this window.

    DQD4 dates the point just after taking the command, before sampling the
    first echo. The two MCU intervals telescope even across counter wrap.
    """
    cmd, received, read = [
        diag[k]
        for k in ("disarm_seq", "disarm_source_to_rx_us", "disarm_rx_to_read_us")
    ]
    require(
        all(type(x) is int and 0 <= x < MOD for x in (cmd, received, read))
        and cmd
        and received + read < MOD // 2,
        "diagnostic fields",
    )
    require(
        sum((b["sample_us"] - a["sample_us"]) % MOD for a, b in pairwise(rows))
        < MOD // 2,
        "ambiguous sample epoch",
    )
    i = next((i for i, r in enumerate(rows) if r["command_seq"] == cmd), None)
    if i is None or i < 2:
        return []
    samples = [r["sample_us"] for r in rows]
    out = []
    for k in range(i):
        rx = (samples[k] + received) % MOD
        take = (rx + read) % MOD
        # Both the slot write and post-take stamp have to fit their brackets.
        if (samples[i] - rx) % MOD <= (samples[i] - samples[i - 2]) % MOD and (
            samples[i] - take
        ) % MOD <= (samples[i] - samples[i - 1]) % MOD:
            out.append((k, rx))
    return out


def overlap(rows, pair, diag, ppm):
    """Conservative inner window between two accepted MCU slot writes.

    Conditional on a matched earlier DISARM source, single sender, no ID
    reuse, and continuous clock rate within +/-ppm over short intervals.
    Compare elapsed times only. Allow one MCU us per leg and two host us
    per timestamp. The earlier diagnostic gives a lower bound because the
    Linux record must precede publication, send, and MCU reception.
    """
    require(type(ppm) is int and 0 <= ppm <= 100000, "rate allowance")
    indices = {r["seq"]: i for i, r in enumerate(rows)}
    i, j = (indices[n] for n in pair["first_echoes"])
    require(i >= 2 and j > i + 2, "no inner interval")
    start = rows[i]["sample_us"]
    end = rows[j - 2]["sample_us"]
    sources = anchor_candidates(rows, diag)
    require(sources, "no compatible diagnostic source")
    # S[i] is no later than any earlier callback plus the scaled sample gap.
    latest, ref = min(
        (r["rx_ns"] + ((dt + 1) * (1000000 + ppm) + 999) // 1000 + 4000, r["seq"])
        for r in rows[: i + 1]
        if (dt := (start - r["sample_us"]) % MOD) <= 500000
    )
    # Split at S[i] to keep both rate conversions within 500 ms. If source
    # identity is ambiguous, take the weakest compatible lower bound.
    lows = []
    for k, rx in sources:
        left, right = (start - rx) % MOD, (end - start) % MOD
        require(k < i and 0 < left <= 500000 and 0 < right <= 500000, "anchor distance")
        lows.append(rows[k]["ns"] + (left + right - 2) * (1000000 - ppm) // 1000 - 4000)
    earliest = min(lows)
    spans = []
    for r in rows:
        if r["ns"] - r["rx_ns"] >= LIMIT_US * 1000:
            duration = max(0, min(earliest, r["ns"]) - max(latest, r["rx_ns"]))
            spans.append([r["seq"], max(0, duration - 4000) // 1000])
    return {
        "ppm": ppm,
        "commands": pair["commands"],
        "anchor": diag["disarm_seq"],
        "compatible_sources": [rows[k]["seq"] for k, _ in sources],
        "upper_reference": ref,
        "inner_us": max(0, earliest - latest) // 1000,
        "callback_to_record_overlap_floor_us": spans,
    }


def analyze(root, sources):
    binding = json.loads((root / "binding.json").read_bytes())["files"]
    for key, digest in PINS.items():
        require(
            binding.get(key) == digest
            and hashlib.sha256((sources / key).read_bytes()).hexdigest() == digest,
            "wrong stock code: " + key,
        )
    before, after = [
        json.loads((root / (k + ".json")).read_bytes()) for k in ("before", "after")
    ]
    windows = [json.loads(s) for s in (root / "windows.jsonl").read_text().splitlines()]
    require(before["result"]["blockers"] == after["result"]["blockers"] == [], "health")
    total = review(before["end"], windows, after["end"])["combined"]
    table = {r["seq"]: r for w in windows for r in w["setup"]["events"]}
    rows = [table[(total["first"] + i) % MOD] for i in range(total["intervals"] + 1)]
    gaps = intervals(rows)
    split = []
    for left, right in pairwise([before["end"], *windows]):
        a, b = left["raw"], right["raw"]
        count = (b["mcu_seq"] - a["mcu_seq"]) % MOD
        require(
            a["mode"] == b["mode"] == "shadow"
            and all(
                type(r[k]) is int and r[k] >= 0
                for r in (a, b)
                for k in ("received", "sent", "inferred", "loop_missed")
            )
            and b["received"] - a["received"] == count,
            "counter coverage",
        )
        diffs = {k: b[k] - a[k] for k in ("sent", "inferred", "loop_missed")}
        require(min(diffs.values()) >= 0, "reset")
        split.append(
            dict(
                diffs,
                first=a["mcu_seq"],
                last=b["mcu_seq"],
                echo_advance=(b["mcu_command_seq"] - a["mcu_command_seq"]) % MOD,
            )
        )
    # A jump in the echo sequence can hide commands. Never attribute their
    # entire interval to a single pair of consecutive host identifiers.
    jumps = sum(
        (b["command_seq"] - a["command_seq"]) % MOD > 1 for a, b in pairwise(rows)
    )
    require(not jumps and gaps, "missing adjacent command coverage")
    aligned = []
    for gap in gaps:
        if gap["slot_write_gap_us"][0] < LIMIT_US:
            continue
        # Only use a preceding snapshot, never borrow a later diagnostic.
        index = next(
            i for i, r in enumerate(rows) if r["seq"] == gap["first_echoes"][0]
        )
        prior = {r["seq"] for r in rows[:index]}
        snaps = [w for w in windows if w["raw"]["mcu_seq"] in prior]
        if snaps:
            diag = snaps[-1]["raw"]["mcu_runtime"]
            if (
                diag.get("disarm_seq") in {r["command_seq"] for r in rows[2:index]}
                and diag.get("disarm_seq") != rows[1]["command_seq"]
            ):
                require(
                    any(
                        r["command_seq"] == diag["disarm_seq"]
                        for r in snaps[-1]["setup"]["events"]
                    ),
                    "unmatched diagnostic",
                )
                aligned.extend(overlap(rows, gap, diag, ppm) for ppm in (10000, 100000))
    return {
        "conditional_overlap": aligned,
        "clock_assumption_verified": False,
        "hardware_clearance": False,
        "firmware_attested": False,
        "dispatch_times_known": False,
        "clock": "MCU micros",
        "segments": split,
        "frames": len(rows),
        "bounded_pairs": len(gaps),
        "echo_changes": sum(
            a["command_seq"] != b["command_seq"] for a, b in pairwise(rows)
        ),
        "possible_ge_75000_us": [
            r for r in gaps if r["slot_write_gap_us"][1] >= LIMIT_US
        ],
        "certain_ge_75000_us": sum(r["slot_write_gap_us"][0] >= LIMIT_US for r in gaps),
        "max_other_upper_us": max(
            (
                r["slot_write_gap_us"][1]
                for r in gaps
                if r["slot_write_gap_us"][1] < LIMIT_US
            ),
            default=None,
        ),
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument(
        "sources", type=Path, help="stock tree containing sketch/ and python/"
    )
    args = parser.parse_args()
    print(json.dumps(analyze(args.archive, args.sources), indent=2))
