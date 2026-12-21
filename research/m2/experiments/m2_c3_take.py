"""Offline C3 peer timing. A peer take is not a physical MCU observation."""

import json
import sys
from collections import Counter, defaultdict
from pathlib import Path

import m2_c3_stream as stream
import m2_c3_stream_review as review
import m2_host_timing as trace
from m2_luwu_concurrent import check, summary
from m2_read_span import TTL

DELAYS_MS = (0, 2, 4, 6, 8, 10)


def picks(arrivals, ticks, delay_ns=0):
    """Replay a single ordered latest-wins mailbox, no extrapolated final tick."""
    check(type(delay_ns) is int and delay_ns >= 0, "negative delay")
    previous = 0
    for expected, (number, _, at) in enumerate(arrivals, 1):
        check(number == expected and at > previous, "arrival order")
        previous = at
    prior_seq = prior_at = active = 0
    output = {}
    for seq, at, echo in ticks:
        check(seq > prior_seq and at > prior_at, "tick order")
        prior_seq, prior_at = seq, at
        while active < len(arrivals) and arrivals[active][2] + delay_ns <= at:
            active += 1
        if not delay_ns:
            check(echo == active, "echo is not latest")
        if active:
            output.setdefault(active, (seq, at))
    return output


def verify(data, events, mode, inject):
    review.verify(data, events, mode, inject)
    ticks, arrivals = data["takes"], data["arrivals"]
    source_times = {}
    first, start = data["inputs"][0][:2]
    check(len(ticks) == stream.COUNT, "incomplete peer clock")
    for i, (seq, at, _) in enumerate(ticks):
        check(seq == first + i and at >= start + i * stream.NS, "bad tick")
        source_times[seq] = at
    for seq, due, posted, _ in data["inputs"]:
        check(due <= source_times[seq] <= posted, "wrong pick phase")
    observed = picks(arrivals, ticks)
    tx = [e for e in events if e.outcome == trace.SENT]
    result = []
    for t, (number, sample, arrived) in zip(tx, arrivals, strict=True):
        check(
            number == t.command
            and sample == t.sample_us
            and source_times[t.source] <= t.rx_ns <= t.begin <= arrived,
            "wrong command lineage",
        )
        tick, at = observed.get(number, (None, None))
        if tick is not None:
            check(tick > t.source and at >= arrived, "noncausal take")
        result.append(
            {
                "number": number,
                "source": t.source,
                "start": source_times[t.source],
                "submit": t.begin,
                "received": arrived,
                "tick": tick,
                "take": at,
            }
        )
    last = 0
    for before, after in data["polls"]:
        check(last < before <= after, "lease overlap")
        last = after
    check(last, "no lease work")
    return result


def timeline(rows, ticks, selections):
    """Both old and incoming ages matter. Keep checking after the first breach
    only for diagnostics. The old and new lists may overlap.
    """
    active = None
    old, new, first = [], [], None
    changes = {seq: rows[n - 1] for n, (seq, _) in selections.items()}
    for seq, at, _ in ticks:
        if active is not None and at - active["start"] >= TTL:
            old.append(seq)
        if seq in changes:
            active = changes[seq]
            if at - active["start"] >= TTL:
                new.append(seq)
        if first is None and (old or new):
            first = seq
    return {"old": old, "new": new, "first": first}


def measure(data, events, mode, inject):
    rows = verify(data, events, mode, inject)
    ticks = data["takes"]
    metrics = defaultdict(list)
    cutoff = ticks[0][0] + 20
    end = ticks[-1][0]
    times = {s: t for s, t, _ in ticks}
    for a, b in data["polls"]:
        if times[cutoff] <= a <= times[end]:
            metrics["lease"].append(b - a)
    # Include all observed input intervals after warm-up, excluding the
    # final source because its next tick lies outside the capture.
    eligible = [r for r in rows if cutoff <= r["source"] < end]
    sweep = {}
    for delay in DELAYS_MS:
        selected = picks(data["arrivals"], ticks, delay * 1_000_000)
        missed = [
            r["source"]
            for r in eligible
            if selected.get(r["number"], (None,))[0] != r["source"] + 1
        ]
        sweep[delay] = dict(missed=missed, **timeline(rows, ticks, selected))
    for r in eligible:
        metrics["source_to_submit"].append(r["submit"] - r["start"])
        metrics["submit_to_peer"].append(r["received"] - r["submit"])
        metrics["source_to_peer"].append(r["received"] - r["start"])
        if r["take"] is not None:
            metrics["source_to_pick"].append(r["take"] - r["start"])
            metrics["peer_to_pick"].append(r["take"] - r["received"])
    return {
        "rows": rows,
        "ticks": ticks,
        "metrics": metrics,
        "sweep": sweep,
        "skipped": data["skipped"],
        "pending": [r["number"] for r in rows if r["received"] > ticks[-1][1]],
        "overwritten": [
            r["number"]
            for r in rows
            if r["received"] <= ticks[-1][1] and r["tick"] is None
        ],
    }


def load(folder, mode, inject, tree):
    log = folder.with_suffix(".log").read_text()
    check(
        not any(
            word in log
            for word in (
                "Traceback",
                "Exception in thread",
                "[motion-access]",
                "[speech-mouth]",
                "Failed to run user-provided",
            )
        ),
        "worker error",
    )
    data = json.loads((folder / "run.json").read_bytes())
    pins = data["pins"].copy()
    check(
        len(pins.pop(stream.slot.COCKPIT)) == 64
        and pins
        == {
            k: v
            for k, v in stream.slot.builds.build.inventory(tree).items()
            if k != stream.slot.COCKPIT
        },
        "host mismatch",
    )
    events = trace.decode((folder / "trace.bin").read_bytes())
    if "takes" not in data:
        check(folder.name.startswith("legacy-"), "missing peer")
        review.verify(data, events, mode, inject)
        return None
    return measure(data, events, mode, inject)


def batch(root):
    hosts = stream.slot.host_pair()
    check(
        [k for k in hosts["full"] if hosts["full"][k] != hosts["lite"][k]]
        == ["motion_access.py"],
        "mixed arms",
    )
    hosts["first"] = hosts["history"] = stream.candidate(hosts["lite"])
    report = {}
    for mode in stream.VARIANTS:
        load(root / f"legacy-{mode}", mode, True, hosts[mode])
        if mode == "first":
            continue
        for condition in ["faults"] if mode == "history" else ["normal", "faults"]:
            faults = condition == "faults"
            runs = [
                load(root / f"{i}-{mode}-{condition}", mode, faults, hosts[mode])
                for i in range(4 if faults else 8)
            ]
            metrics = defaultdict(list)
            counts = Counter()
            for trial in runs:
                for k, v in trial.pop("metrics").items():
                    metrics[k].extend(v)
                counts.update(
                    sent=len(trial["rows"]),
                    pending=len(trial["pending"]),
                    overwritten=len(trial["overwritten"]),
                    skipped=trial["skipped"],
                )
            report[f"{mode}-{condition}"] = {
                "counts": counts,
                "us": {k: summary(v) for k, v in metrics.items()},
                "missed": {
                    delay: sum(len(t["sweep"][delay]["missed"]) for t in runs)
                    for delay in DELAYS_MS
                },
                "runs": runs,
            }
    return report


if __name__ == "__main__":
    print(json.dumps(batch(Path(sys.argv[1])), sort_keys=True))
