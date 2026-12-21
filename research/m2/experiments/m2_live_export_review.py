"""Audit concurrent export against actual peer picks and a fixed-cadence replay."""

import itertools
import json
import re
import sys
from pathlib import Path

import m2_live_export as test
import m2_ring_review as review
from m2_luwu_concurrent import check, summary
from m2_read_span import TTL

NS = test.stream.NS


def verify_reads(data, mode):
    log = data["storage_probe"]["export"]
    check(
        log["mode"] == mode
        and mode in test.MODES
        and len(log["reads"]) == test.REQUESTS,
        "export configuration",
    )
    check(
        log["tid"] > 0
        and log["tid"] not in set(data["roles"].values()) | set(data["rx"][0][6:9:2]),
        "export identity",
    )
    zero = data["takes"][test.FIRST - 1][1]
    prev = 0
    for i, (due, asked, held, end, post, done, cpu, size, sha) in enumerate(
        log["reads"]
    ):
        check(
            due == zero + (i * test.INTERVAL + 2) * NS + (i % 4) * 2000000
            and prev <= asked
            and due <= asked <= held <= end <= post <= done < data["takes"][-1][1]
            and cpu >= 0,
            "export time",
        )
        if mode in test.IDLE:
            check(
                size == 0 and sha is None and asked == held == end == post, "idle read"
            )
        else:
            check(
                size > 0 and isinstance(sha, str) and re.fullmatch("[0-9a-f]{64}", sha),
                "JSON evidence",
            )
        prev = done
    return log["reads"]


def picks(ticks, commands, source, periodic):
    # Re-use the exact observed arrivals for a sensitivity check. A delayed
    # peer also delays its feedback. Replaying time does not undo that delay.
    active = consumed = 0
    chosen = {}
    worst = None
    overdue = []
    for seq, at, echo in ticks:
        while consumed < len(commands) and commands[consumed][2] <= at:
            consumed += 1
        if not periodic:
            check(consumed == echo, "pick mismatch")
        if consumed:
            chosen.setdefault(consumed, seq)
        for n in {active, consumed} - {0}:
            sample = commands[n - 1][1]
            src, started = source[sample]
            check(src < seq and started <= at, "noncausal source")
            entry = (at - started, seq, src, n)
            if worst is None or entry > worst:
                worst = entry
            if entry[0] >= TTL:
                overdue.append(entry)
        active = consumed
    first = ticks[0][0] + 20
    end = ticks[-1][0]
    eligible = [
        (n, source[s][0]) for n, s, _ in commands if first <= source[s][0] < end
    ]
    return {
        "eligible": len(eligible),
        "missed": [seq for n, seq in eligible if chosen.get(n) != seq + 1],
        "overdue": overdue,
        "worst": worst,
    }


def analyze(path, mode, tree):
    audit = review.audit(path, "plain" if mode in test.ORIGINAL else "packed", tree)
    data = json.loads((path / "run.json").read_bytes())
    calls = verify_reads(data, mode)
    ticks = data["takes"]
    commands = data["arrivals"]
    due = {s: t for s, t, _, _ in data["inputs"]}
    fixed = [(s, due[s], 0) for s, _, _ in ticks]
    source = {r[1]: (s, t) for r, (s, t, _) in zip(data["rx"], ticks, strict=True)}
    check(len(source) == len(ticks), "source identity")
    actual = picks(ticks, commands, source, False)
    virtual = picks(fixed, commands, source, True)
    check(
        actual["missed"] == audit["late_picks"]
        and (actual["overdue"][0][1] if actual["overdue"] else None)
        == audit["first_expiry"],
        "pick review",
    )
    waits = [(s, t - due[s]) for s, t, _ in ticks]
    intervals = [(at, done) for _, at, _, _, _, done, *_ in calls]
    gaps = [(s, at, t) for (_, at, _), (s, t, _) in itertools.pairwise(ticks)]
    # Also report lateness outside each 250 ms request window. Do not
    # count these as independent trials or infer causality from overlap.
    windows = [(t, t + 250_000_000) for t, *_ in calls]

    def near(s):
        return any(a <= due[s] < b for a, b in windows)

    windows_hit = sum(
        any(a <= due[s] < b and lag >= NS for s, lag in waits) for a, b in windows
    )
    probe = data["storage_probe"]
    own_gc = [
        b - a for _, a, tid, _, b, _ in probe["gc"] if tid == probe["export"]["tid"]
    ]
    return {
        "mode": mode,
        "actual": actual,
        "periodic": virtual,
        "skipped": audit["missed_slot"],
        "pending": audit["pending"],
        "overwritten": audit["overwritten"],
        "max_tx_gap_us": audit["send_gap"]["max_us"],
        "sent": audit["sent"],
        "max_tick_gap_us": max(t - at for s, at, t in gaps) / 1000,
        "lock_us": summary([end - held for _, _, held, end, *_ in calls]),
        "wall_us": summary([b - a for a, b in intervals]),
        "reader_cpu_us": summary([r[6] for r in calls]),
        "bytes": [min(r[7] for r in calls), max(r[7] for r in calls)],
        "gc_on_reader": summary(own_gc) if own_gc else None,
        "tick_lag_us": summary([lag for s, lag in waits]),
        "delayed_ticks": [s for s, lag in waits if lag >= NS],
        "outside_delayed_ticks": [s for s, lag in waits if lag >= NS and not near(s)],
        "late_windows": windows_hit,
        "outside_misses": [s for s in actual["missed"] if not near(s)],
        "hardware_clearance": False,
    }


if __name__ == "__main__":
    tree = test.stream.slot.host_pair()["lite"]
    print(
        json.dumps(
            [
                analyze(Path(sys.argv[1]) / f"{i}-{mode}", mode, tree)
                for i, mode in enumerate(test.ORDER)
            ],
            sort_keys=True,
        )
    )
