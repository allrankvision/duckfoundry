"""Trace feedback age without changing dispatch or projecting across clocks.

Host submission is later than the MCU sample. A small submission-to-decision
interval cannot certify arrival, selection or freshness at a later tick.
"""

import argparse
import io
import json
from pathlib import Path

if __package__:
    from . import m2_host_timing as host
    from . import m2_stream_review as stream
else:
    import m2_host_timing as host
    import m2_stream_review as stream

require = host.require


def decisions(rows, queue, mcu):
    """Only commands whose feedback has a measured submission in this run."""
    times = {r[1]: r for r in queue}
    require(len(times) == len(queue), "duplicate submission")
    sent = {r.command: r for r in rows if r.outcome == host.SENT and r.source in times}
    result = []
    pending = []
    received = set()
    source_times = {}
    for line in io.BytesIO(mcu):
        if line.startswith(b"rx,"):
            stamp, cmd, source, count = map(int, line.split(b",")[1:])
            require(count == len(pending), "pending command count")
            pending.append((stamp, cmd, source))
            continue
        if line.startswith(b"tick,"):
            _, seq, sample, check, batch, selected, latest, _, active = map(
                int, line.split(b",")[1:]
            )
            if seq in times:
                require(
                    times[seq][2] == sample and seq not in source_times,
                    "sample mismatch",
                )
                source_times[seq] = sample
            require(
                len(pending) == batch
                and (selected, latest) == (pending[-1][1:] if batch else (0, 0)),
                "selected command",
            )
        elif line.startswith(b"stop,"):
            check, selected, batch = map(int, line.split(b",")[1:])
            require(
                len(pending) == batch and pending[-1][1:] == (selected, 0),
                "terminal command",
            )
            active = 0
            seq = None
        else:
            continue
        for stamp, cmd, source in pending:
            if cmd not in sent:
                continue
            r = sent[cmd]
            require(
                cmd not in received
                and source_times.get(r.source) == r.sample_us == source
                and source <= stamp <= check,
                "command source",
            )
            received.add(cmd)
            _, _, _, submitted, started, ok = times[r.source]
            require(
                ok is True and submitted <= started <= r.rx_ns <= r.point, "host order"
            )
            taken = cmd == selected
            result.append(
                {
                    "command": cmd,
                    "source": r.source,
                    "tick": seq,
                    "active": bool(active),
                    "selected": taken,
                    "queue_ns": started - submitted,
                    "application_ns": r.point - r.rx_ns,
                    "from_submission_ns": r.point - submitted,
                    "at_rx_us": stamp - source,
                    "at_check_us": check - source if taken else None,
                }
            )
        pending.clear()
    require(not pending and received == sent.keys(), "missing command callback")
    return result


def summary(events):
    overdue = [r for r in events if r["selected"] and r["at_check_us"] >= 75000]
    return {
        "observed": len(events),
        "selected": sum(r["selected"] for r in events),
        "expired_at_check": len(overdue),
        "application_flags": sum(r["application_ns"] >= 75_000_000 for r in events),
        "submission_flags": sum(r["from_submission_ns"] >= 75_000_000 for r in events),
        "missed_at_submission": sum(
            r["from_submission_ns"] < 75_000_000 for r in overdue
        ),
        "missed_at_mcu_rx": sum(r["at_rx_us"] < 75000 for r in overdue),
        "flagged_or_expired": [
            r
            for r in events
            if r["from_submission_ns"] >= 75_000_000
            or (r["selected"] and r["at_check_us"] >= 75000)
        ],
        "eligible_for_acceptance": False,
    }


def check(folder):
    verified = {}
    stream.review(folder, inputs=verified)
    d = verified["data"]
    require(d.get("queue_trace") is True, "missing submission trace")
    files = verified["files"]
    return summary(
        decisions(
            verified["rows"],
            json.loads(files["queue.json"]),
            files["mcu.csv"],
        )
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path, nargs="+")
    for path in parser.parse_args().folder:
        print(json.dumps({"path": str(path), **check(path)}))
