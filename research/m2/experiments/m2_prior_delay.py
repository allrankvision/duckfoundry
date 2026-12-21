"""Offline M2T1 first-refusal context, with independently anchored report phase.

Only the relative change in two consecutive sample-to-decode delays is
observable here. No Router timestamps or cross-clock offsets are inferred.
"""

import argparse
import hashlib
import json
from pathlib import Path

import m2_history_replay as history
import numpy as np

require = history.require
WATCH = {
    "rt01": "69829411853665aa2a9966e3e50c52277dcdba20d5238d3ca97b4aa7e0c2eac5",
    "rt02": "555f4c8fc48434f8b673c4b79ac541066e9d9b20efd9a63c7bd985b0fc8e763c",
}
START, END = 3000, 183000  # report counters freeze before END
PAD_NS = history.clock.PAD_NS


def phase(rows, samples, missing):
    """One-based successful report index, modulo 100. Never advance on loss."""
    offsets = set()
    previous = -1
    for row in rows:
        watch = row["watch"]
        seq = watch["voltage_seq"]
        stamp = samples.get(seq)
        require(
            previous < seq <= row["mcu_seq"]
            and stamp is not None
            and stamp[0] == watch["voltage_sample_us"]
            and stamp[1] <= watch["voltage_rx_ns"] <= watch["read_ns"]
            and samples[row["mcu_seq"]] == (row["mcu_sample_us"], watch["rx_ns"])
            and not row["enabled"]
            and not row["arming"]
            and row["mode"] == "shadow",
            "unpaired voltage snapshot",
        )
        previous = seq
        if START <= seq < END:
            offsets.add((seq - sum(n < seq for n in missing)) % 100)
    require(len(offsets) == 1, "ambiguous voltage phase")
    return offsets.pop()


def slots(seq, lost, offset):
    """Which message was due with the previous successful primary?"""
    index = (seq - np.searchsorted(lost, seq) - offset) % 100
    return {
        6: index == 54,
        7: index % 20 == 7,
        10: index % 10 == 1,
        11: index == 0,
        12: index == 96,
    }


def covered(stamps, periods):
    """Upper bound for recorded work inside each adjacent decode interval.

    Expand each work period *and* each observation interval by clock padding.
    Summing overlapping work is deliberate. It can only weaken the lower bound.
    """
    a, b = periods.T
    require(np.all(a <= b) and np.all(a[1:] >= b[:-1]), "unordered work")

    def until(x):
        # Integral of the number of expanded intervals active at t.
        def ramp(edges):
            n = np.searchsorted(edges, x)
            return n * x - np.cumsum(np.r_[0, edges])[n]

        return ramp(a - PAD_NS) - ramp(b + PAD_NS)

    return until(stamps[1:] + PAD_NS) - until(stamps[:-1] - PAD_NS)


def intervals(sample, rx, trace, tx, gc):
    require(
        np.all(np.diff(sample) > 0)
        and np.all(np.diff(rx) > 0)
        and np.all(trace >= rx)
        and np.all(trace[:-1] <= rx[1:]),
        "disordered callbacks",
    )
    gap = np.diff(sample)
    excess = np.diff(rx) - 1000 * gap
    work = (trace - rx)[:-1] + 2 * PAD_NS
    send = covered(rx, tx)
    collect = covered(rx, gc)
    # Sensitivity bound assuming at most 1050 host ns per MCU us.
    # Add a full microsecond of quantization to the observed interval.
    lower = excess - 50 * gap - 1050 - 2 * PAD_NS - work - send - collect
    return {
        "sample_gap_us": gap,
        "decode_gap_ns": np.diff(rx),
        "excess_ns": excess,
        "trace_upper_ns": work,
        "tx_upper_ns": send,
        "gc_upper_ns": collect,
        "residual_lower_ns": lower,
    }


def analyze(root, label):
    frames, _, events = history.source(root, label)
    words = json.loads((root / "clock.json").read_bytes())["words"]
    require(
        len(events) == len(set(events)) == words[16]
        and all(
            words[i + 1] >> 16 & 255 == 3 for i in range(78, 78 + 4 * len(events), 4)
        ),
        "primary log",
    )

    def pinned(name, digest):
        raw = (root / name).read_bytes()
        require(hashlib.sha256(raw).hexdigest() == digest, "changed " + name)
        return raw

    checks = json.loads((root / "info.json").read_bytes())["sha256"]

    def tape(i, fmt):
        return np.frombuffer(pinned(f"tape{i}.bin", checks[i]), dtype=fmt)

    r = tape(0, "<16u4,<2u8")
    seq, sample = r["f0"][:, :2].astype("i8").T
    rx, trace = r["f1"].astype("i8").T
    tx = tape(1, "<5u4,<2u8")["f1"].astype("i8")
    gc = tape(2, "<u4,<2u8")["f1"].astype("i8")
    missing = sorted(set(range(START, END)).difference(n for n, _ in frames))
    require(
        set(events) - {n for n, _ in frames} == set(missing)
        and len(events) - words[17] == len(missing),
        "missing primary",
    )
    watch = [json.loads(l) for l in pinned("monitor.jsonl", WATCH[label]).splitlines()]
    samples = dict(zip(seq, zip(sample, rx, strict=True), strict=True))
    offset = phase(watch, samples, missing)
    delivered = np.array([n for n, _ in frames])
    for ch, due in slots(delivered, missing, offset).items():
        require(int(due.sum()) == words[13 + 5 * ch], "scheduled count mismatch")
    # Channels gated by reports % 500 cannot generally be recovered from
    # voltage alone. Never interpret an empty list as absence of all traffic.
    prev = seq[1:]
    target = prev + 1
    valid = (seq[:-1] >= START) & (target < END) & (np.diff(seq) == 1)
    fail = np.isin(target, events)
    require(int((valid & fail).sum()) == len(events), "missing context")
    delta = intervals(sample, rx, trace, tx, gc)
    due = slots(prev, missing, offset)
    residual = delta["residual_lower_ns"]
    excess = delta["excess_ns"]

    def counts(q):
        mask = valid & q
        return {
            "total": int(mask.sum()),
            "first_blocked": int((mask & fail).sum()),
            "lost": int(np.isin(target[mask], missing).sum()),
        }

    def record(i):
        return {
            "prior": int(prev[i]),
            "target": int(target[i]),
            "channels_mod_100": [int(k) for k, v in due.items() if v[i]],
            **{k: int(v[i]) for k, v in delta.items()},
        }

    records = []
    for j, i in enumerate(np.flatnonzero(fail)):
        k = 78 + j * 4
        require(target[i] == words[k], "event order")
        records.append(
            record(i)
            | {
                "room": words[k + 2] & 65535,
                "duration_us": words[k + 3] >> 16,
                "recovered": bool(target[i] not in missing),
            }
        )
    pair = valid & due[6]
    control = pair & ~fail
    require(control.any(), "no matched controls")
    most = int(np.argmax(np.where(control, excess, -(2**60))))
    return {
        "offset_mod_100": offset,
        "voltage_samples": sum(START <= x["watch"]["voltage_seq"] < END for x in watch),
        "frames": len(frames),
        "all": counts(valid),
        "pair": counts(pair),
        "diagnostic": counts(due[10]),
        "pair_accepted": words[44],
        "pair_first_blocked": words[46],
        "sensitivity": {
            key: {str(ms): counts(v >= ms * 1000000) for ms in (0, 2, 4, 6, 8)}
            for key, v in (("excess_ms", excess), ("residual_ms", residual))
        },
        "largest_pair_control": record(most),
        "events": records,
        "router_time_known": False,
        "hardware_clearance": False,
    }


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("runs", type=Path)
    args = p.parse_args()
    print(
        json.dumps(
            {
                k: analyze(args.runs / f"m2-controller-20261219-p0-{s}" / "probe01", k)
                for k, s in (("rt01", "rt"), ("rt02", "rt02"))
            },
            indent=2,
        )
    )
