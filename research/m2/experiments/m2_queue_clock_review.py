"""Reconstruct bound intervals at the Bridge queue, separately from peer picks."""

import json
import sys
from pathlib import Path

import m2_c3_stream as stream
import m2_queue_clock as clock
import m2_ring_review as review
from m2_luwu_concurrent import check, summary


def stages(row, raw, previous):
    (
        seq,
        depth,
        waiting,
        put,
        notify,
        lo,
        hi,
        wait,
        resume,
        acquired,
        pop,
        writer_in,
        writer_out,
        sleeping,
        awake,
        locked,
        read,
        writer,
        reader,
    ) = row
    frame, _, _, _, start, _, producer, begin, consumer, done = raw
    check(
        all(type(v) is int and v >= 0 for v in row)
        and seq == frame
        and writer == producer
        and reader == consumer
        and writer != reader,
        "identity",
    )
    check(
        depth >= 1
        and waiting in (0, 1)
        and writer_in <= writer_out
        and start <= put <= notify <= lo <= hi
        and lo <= pop <= begin <= done
        and previous <= pop,
        "queue order",
    )
    # hi is the writer's next timestamp, not a lower bound on consumer activity.
    check(
        bool(waiting) == bool(resume) and sleeping <= awake <= locked <= read,
        "wait record",
    )
    out = {
        "seq": seq,
        "depth": depth,
        "total": begin - start,
        "to_put": put - start,
        "notify": notify - put,
        "held": lo - notify,
        "release_width": hi - lo,
        "writer_cpu": writer_out - writer_in,
        "entry": begin - pop,
    }
    if waiting:
        check(
            depth == 1
            and put <= resume <= acquired <= pop
            and lo <= acquired
            and previous <= put
            and (previous <= wait <= put if previous else wait <= put),
            "wake order",
        )
        out.update(
            before_restore_min=max(0, resume - hi),
            before_restore_max=max(0, resume - lo),
            restore=acquired - resume,
            restore_cpu=locked - awake,
            dispatch=pop - acquired,
        )
        if wait:
            out["park_to_wake_cpu"] = awake - sleeping
            out["park_to_wake"] = resume - wait
            # CPU stamps enclose the entire wait. This intentionally subtracts
            # even CPU consumed *before* the producer released its lock.
            out["post_release_off_cpu_min"] = max(
                0, out["before_restore_min"] - out["park_to_wake_cpu"]
            )
        else:
            check(not sleeping, "unpaired start")
    else:
        check(not any((wait, acquired, sleeping, awake, locked)), "unexpected wake")
        out["backlog"] = max(0, previous - notify)
    return out


def timelines(data, mode):
    q = data["queue_clock"]
    check(q["fields"] == clock.FIELDS and q["mode"] == mode, "schema")
    probe = data["storage_probe"]
    periods = []
    for (_, a, tid, _, b, _), (owner, cost) in zip(
        probe["gc"], probe["gc_cpu"], strict=True
    ):
        check(tid == owner and type(cost) is int and cost >= 0, "GC owner")
        periods.append((a, b, tid, cost))
    arrivals = {s: (n, t) for n, s, t in data["arrivals"]}
    check(len(arrivals) == len(data["arrivals"]), "ambiguous sample")
    ticks = {s: t for s, t, _ in data["takes"]}
    commands = {s: n for s, _, n in data["takes"]}
    prior = 0
    rows = []
    for row, raw in zip(q["rows"], data["rx"], strict=True):
        r = stages(row, raw, prior)
        prior = raw[9]
        r["gc_overlap"] = review.overlap(
            raw[4], raw[7], [(a, b) for a, b, _, _ in periods]
        )
        r["collections"] = [
            {
                "role": "producer"
                if tid == raw[6]
                else "consumer"
                if tid == raw[8]
                else "other",
                "wall": b - a,
                "cpu": cost,
                "start_offset": a - raw[4],
                "stop_offset": b - raw[4],
            }
            for a, b, tid, cost in periods
            if b > raw[4] and a < raw[7]
        ]
        seq = raw[0]
        r["next_margin"] = None
        if raw[1] in arrivals and seq + 1 in ticks:
            command, at = arrivals[raw[1]]
            r["next_margin"] = ticks[seq + 1] - at
            r["picked_next"] = commands[seq + 1] == command
        rows.append(r)
    return rows


def report(folder, mode, tree):
    root = folder / mode
    data = json.loads((root / "run.json").read_bytes())
    result = review.audit(root, "plain" if mode == "calibrate" else mode, tree)
    rows = timelines(data, mode)
    eligible = [r for r in rows[20:] if r["next_margin"] is not None]
    check(
        [r["seq"] for r in eligible if not r["picked_next"]] == result["late_picks"],
        "miss count",
    )
    check(max(r["total"] for r in rows) / 1000 == result["queue"]["max_us"], "peak")
    result["eligible"] = len(eligible)
    result["mode"] = mode
    result["depth_max"] = max(r["depth"] for r in rows)
    result["peak_ns"] = max(rows, key=lambda x: x["total"])
    result["tightest_ns"] = min(eligible, key=lambda x: x["next_margin"])
    result["peak_without_gc_ns"] = max(
        (r for r in rows if not r["gc_overlap"]), key=lambda x: x["total"]
    )
    result["stages_us"] = {
        k: summary([r[k] for r in rows if k in r])
        for k in (
            "total",
            "held",
            "release_width",
            "before_restore_min",
            "before_restore_max",
            "restore",
            "restore_cpu",
            "park_to_wake_cpu",
            "post_release_off_cpu_min",
            "entry",
        )
    }
    if mode == "calibrate":
        observed = {r["seq"]: r for r in rows}
        result["faults_ns"] = []
        for seq, kind in clock.FAULTS.items():
            r = observed[seq]
            check(
                r["held" if kind == "held" else "restore"] >= 12_000_000,
                "missing delay",
            )
            result["faults_ns"].append(dict(r, kind=kind))
    return result


if __name__ == "__main__":
    tree = stream.slot.host_pair()["lite"]
    print(
        json.dumps(
            [report(Path(sys.argv[1]), mode, tree) for mode in clock.ORDER],
            sort_keys=True,
        )
    )
