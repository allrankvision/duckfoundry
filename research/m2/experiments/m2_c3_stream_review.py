"""Offline join by source ID, sample time and native C3 trace order."""

import json
import sys
from collections import defaultdict
from pathlib import Path

import m2_c3_stream as stream
import m2_host_timing as trace
from m2_luwu_concurrent import check, summary
from m2_read_span import TTL, History, admissible


def verify(record, events, mode, inject):
    src = stream.rows(stream.COUNT)
    targets = stream.FAULTS if inject else {}
    indices = [i for i in range(len(src)) if not any(n < i <= n + 12 for n in targets)]
    check(
        record["mode"] == mode
        and record["inject"] is inject
        and record["inferred"] > 0
        and record["hardware_clearance"] is False,
        "different run",
    )
    roles = record["roles"]
    check(
        set(roles) == {"m2-disarm", "policy50", "voice-motion-lease", "speech-mouth50"},
        "missing workers",
    )
    rx = [r for r in events if r.kind == trace.RX]
    tx = [r for r in events if r.outcome == trace.SENT]
    check(
        [[t.command, t.sample_us] for t in tx] == record["sent"]
        and tx
        and tx[-1].source // 2 - tx[0].source // 2 + 1 - len(tx) == record["skipped"],
        "peer mismatch",
    )
    reads = record["rx"]
    readers = {x[6] for x in reads}
    workers = {x[8] for x in reads}
    check(
        len(readers) == len(workers) == 1
        and len(readers | workers | set(roles.values())) == 6,
        "mixed workers",
    )
    metrics = defaultdict(list)
    faults = {}
    start = record["inputs"][0][1]
    history = []
    by_frame = {t.source: t for t in tx}
    last = 0
    for i, info, line, r in zip(indices, record["inputs"], reads, rx, strict=True):
        seq, due, posted, tag = info
        f, s, first, end, submit, stamp, _, begin, _, returned = line
        check(
            f == seq == r.source == src[i]["seq"]
            and s == r.sample_us == src[i]["sample_us"]
            and due == start + i * stream.NS
            and tag == targets.get(i)
            and r.outcome == trace.PUBLISHED,
            "wrong source",
        )
        check(
            due
            <= posted
            <= first
            <= end
            <= submit
            <= begin
            <= r.rx_ns
            <= r.acquired
            <= r.release_lo
            <= returned
            and last <= begin,
            "time order",
        )
        last = returned
        expected = min(
            [first]
            + [
                h + 8000 + (s - m + 1) * 1050
                for m, h in history[-64:]
                if s - m <= 500000
            ]
        )
        check(expected == stamp, "unexplained stamp")
        history.append((s, first))
        t = by_frame.get(f)
        if t:
            check(t.point >= r.release_lo and t.sample_us == s, "unpublished")
            if mode in ("first", "history"):
                check(
                    t.end - (stamp if mode == "history" else first) < TTL,
                    "late guarded submission",
                )
        if tag:
            delay = {
                "split": end - first,
                "reader": first - posted,
                "queue": begin - submit,
            }[tag]
            check(delay >= 90_000_000 and r.rx_ns - posted >= TTL, "missing pause")
            attempts = [x for x in events if x.kind == trace.TX and x.source == f]
            check(
                attempts and (t or any(a.outcome == trace.REJECTED for a in attempts)),
                "unobserved decision",
            )
            faults[tag] = {
                "frame": f,
                "sent": bool(t),
                "delay_us": delay / 1000,
                "age_at_choice_us": (attempts[-1].point - r.rx_ns) / 1000,
                "peer_to_choice_us": (attempts[-1].point - posted) / 1000,
                "history_to_choice_us": (attempts[-1].point - stamp) / 1000,
            }
        elif not inject and i >= 20:
            for key, span in [
                ("read", first - posted),
                ("unpack_submit", submit - end),
                ("dispatch", begin - submit),
                ("state_decode", r.rx_ns - begin),
                ("rx_lock", r.acquired - r.attempt),
                ("rx_critical", r.release_lo - r.acquired),
            ]:
                metrics[key].append(span)
            if t:
                metrics["dispatch_lock"].append(t.acquired - t.attempt)
                metrics["publish_to_choice"].append(t.point - r.end)
                metrics["peer_to_send"].append(t.end - posted)
                metrics["ready_age"].append(t.point - r.rx_ns)
                if t.requested >= r.end:
                    metrics["published_to_dispatch_entry"].append(t.requested - r.end)
                else:
                    metrics["already_waiting"].append(r.end - t.requested)
    check(len(faults) == len(targets), "fault coverage")
    return metrics, faults


def blind_spots():
    """Virtual source clock. 1 ms of local work. Examine every second frame."""
    result = {}
    for name, lag in [
        ("immediate", lambda i: 0),
        ("constant", lambda i: 100_000_000),
        ("step", lambda i: 100_000_000 if i >= 100 else 0),
        ("ramp", lambda i: min(100_000_000, i * 500_000)),
    ]:
        history = History()
        passed = []
        refused = []
        for i in range(400):
            sample = i * 10000
            sent = 1_000_000_000 + 1000 * sample
            first = sent + lag(i)
            now = first + 1_000_000
            stamp = history.observe(sample, first)
            if i % 2:
                continue
            if not admissible(now, stamp):
                check(now - sent >= TTL, "early reject")
                refused.append(i)
            elif now - sent >= TTL:
                passed.append(i)
        result[name] = {
            "old_passed": len(passed),
            "old_refused": len(refused),
            "first_old_passed": passed[0] if passed else None,
        }
    return result


def review(root):
    result = {}
    trees = stream.slot.host_pair()
    for mode in stream.VARIANTS:
        tree = trees[mode] if mode in trees else stream.candidate(trees["lite"])
        pins = stream.slot.builds.build.inventory(tree)
        series = defaultdict(list)
        faults = []
        sent = []
        for block in range(4):
            for case in ("normal", "faults"):
                path = root / f"{block}-{mode}-{case}"
                log = path.with_suffix(".log").read_text()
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
                    "worker errors",
                )
                record = json.loads((path / "run.json").read_bytes())
                observed = record["pins"].copy()
                check(
                    len(observed.pop(stream.slot.COCKPIT)) == 64
                    and observed
                    == {k: v for k, v in pins.items() if k != stream.slot.COCKPIT},
                    "changed staged files",
                )
                data, delayed = verify(
                    record,
                    trace.decode((path / "trace.bin").read_bytes()),
                    mode,
                    case == "faults",
                )
                if delayed:
                    faults.append(delayed)
                else:
                    for key, values in data.items():
                        series[key].extend(values)
                    sent.append([len(record["sent"]), record["skipped"]])
        result[mode] = {
            "baseline_us": {key: summary(v) for key, v in series.items()},
            "normal_sent_skipped": sent,
            "delayed_sent": {
                tag: sum(f[tag]["sent"] for f in faults)
                for tag in stream.FAULTS.values()
            },
            "delayed": faults,
        }
    return {"arms": result, "synthetic": blind_spots(), "hardware_clearance": False}


if __name__ == "__main__":
    print(json.dumps(review(Path(sys.argv[1])), indent=2))
