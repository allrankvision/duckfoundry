"""Join collection intervals to real local socket and dispatch events."""

import json
import sys
from collections import Counter
from itertools import pairwise
from pathlib import Path
from unittest.mock import patch

import m2_c3_stream as stream
import m2_c3_stream_review as review
import m2_c3_take as peer
import m2_host_timing as trace
import m2_ring_load as trial
from m2_luwu_concurrent import check, summary


def intervals(probe, mode):
    check(
        probe["storage"] == mode
        and tuple(probe["threshold"]) == trial.THRESHOLD
        and sum(probe["kinds"].values()) == probe["retained"] == 6000
        and set(probe["kinds"]) == {"feedback", "tick", "inference", "submit"}
        and (0 < probe["packed"] <= 6000 if mode == "packed" else probe["packed"] == 0),
        "changed trace",
    )
    last = 0
    for gen, a, tid, n, b, num in probe["gc"]:
        check(
            gen in (0, 1, 2)
            and last <= a <= b
            and tid > 0
            and 0 <= n <= 6000
            and num >= 0,
            "bad collection",
        )
        last = b
    return [(x[1], x[4]) for x in probe["gc"]]


def overlap(left, right, periods):
    return sum(max(0, min(b, right) - max(a, left)) for a, b in periods)


def longest_gap(sent, data, received):
    """Split the widest TX interval at the later source's actual peer tick.

    A delayed previous send can even land after the next source tick.
    Preserve that signed contribution instead of clamping it to zero.
    """
    prev, curr = max(pairwise(sent), key=lambda p: p[1].begin - p[0].begin)
    ticks = {s: at for s, at, _ in data["takes"]}
    seq = curr.source
    line = next(x for x in data["rx"] if x[0] == seq)
    rx = next(r for r in received if r.source == seq)
    parts = {
        "tick_spacing": ticks[seq] - ticks[prev.source],
        "previous_offset": ticks[prev.source] - prev.begin,
        "to_enqueue_hook": line[4] - ticks[seq],
        "to_callback": line[7] - line[4],
        "to_decode": rx.rx_ns - line[7],
        "to_rx_attempt": rx.attempt - rx.rx_ns,
        "rx_lock": rx.acquired - rx.attempt,
        "rx_critical": rx.release_lo - rx.acquired,
        "to_submit": curr.begin - rx.release_lo,
    }
    check(sum(parts.values()) == curr.begin - prev.begin, "timing decomposition")
    arrival = next(at for n, _, at in data["arrivals"] if n == curr.command)
    return {
        "sources": [prev.source, seq],
        "parts_us": {k: v / 1000 for k, v in parts.items()},
        "tx_lock_us": (curr.acquired - curr.attempt) / 1000,
        "until_next_tick_us": (ticks[seq + 1] - arrival) / 1000
        if seq + 1 in ticks
        else None,
    }


def audit(path, mode, tree):
    data = json.loads((path / "run.json").read_bytes())
    probe = data["storage_probe"]
    spans = intervals(probe, mode)
    pins = data["pins"].copy()
    check(
        len(pins.pop(stream.slot.COCKPIT)) == 64
        and pins
        == {
            k: v
            for k, v in stream.slot.builds.build.inventory(tree).items()
            if k != stream.slot.COCKPIT
        },
        "changed source",
    )
    log = trace.decode((path / "trace.bin").read_bytes())
    with (
        patch.object(stream, "COUNT", trial.COUNT),
        patch.object(stream, "rows", trial.source),
    ):
        result = peer.measure(data, log, "lite", False)
        metrics, _ = review.verify(data, log, "lite", False)
    inputs = data["inputs"]
    active = [(a, b) for a, b in spans if a < inputs[-1][2] and b >= inputs[0][2]]
    check(active, "no GC")
    sent = [e for e in log if e.outcome == trace.SENT]
    gaps = [(right.source, x.begin, right.begin) for x, right in pairwise(sent)]
    received = [e for e in log if e.kind == trace.RX]
    rows = [(r.source, r.rx_ns, r.release_lo) for r in received]

    def describe(segments):
        seq, begin, end = max(segments, key=lambda group: group[2] - group[1])
        return {
            "frame": seq,
            "max_us": (end - begin) / 1000,
            "overlap_us": overlap(begin, end, active) / 1000,
            "overlaps": sum(bool(overlap(a, b, active)) for _, a, b in segments),
        }

    metrics.update(result["metrics"])
    metrics["dispatch_gap"] = [b - a for _, a, b in gaps]
    counts = Counter(gen for gen, a, _, _, b, _ in probe["gc"] if (a, b) in active)
    return {
        "storage": mode,
        "packed_rows": probe["packed"],
        "python": probe["version"],
        "by_generation": dict(counts),
        "gc_total_us": sum(b - a for a, b in active) / 1000,
        "gc_us": summary([b - a for a, b in active]),
        "send_gap": describe(gaps),
        "breakdown": longest_gap(sent, data, received),
        "after_decode": describe(rows),
        "queue": describe([(x[0], x[4], x[7]) for x in data["rx"]]),
        "us": {key: summary(values) for key, values in metrics.items() if values},
        "sent": len(sent),
        "pending": len(result["pending"]),
        "overwritten": result["overwritten"],
        "missed_slot": data["skipped"],
        "late_picks": result["sweep"][0]["missed"],
        "first_expiry": result["sweep"][0]["first"],
        "hardware_clearance": False,
    }


def batch(root):
    files = stream.slot.host_pair()["lite"]
    return [
        audit(root / f"{i}-{mode}", mode, files) for i, mode in enumerate(trial.ORDER)
    ]


if __name__ == "__main__":
    print(json.dumps(batch(Path(sys.argv[1])), sort_keys=True))
