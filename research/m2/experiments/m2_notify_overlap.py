"""Offline lock overlap witnesses. No attribution of non-overlap to a cause."""

import csv
import json
from bisect import bisect_right
from pathlib import Path

import m2_host_timing as host


def overlaps(rows):
    """Intersect RX acquisition attempts with earlier same-lock send calls.

    A send can occupy the lock while the receiver is also descheduled.
    Count wall-clock intersection, not hypothetical savings after unlocking.
    """
    sends = []
    ends = []
    for r in rows:
        if r.kind == host.TX and r.outcome == host.SENT:
            sends.append(r)
            ends.append(r.end)
        elif r.kind == host.RX and r.outcome == host.PUBLISHED:
            witnesses = []
            for i in range(bisect_right(ends, r.attempt), len(sends)):
                s = sends[i]
                n = min(s.end, r.acquired) - max(s.begin, r.attempt)
                if n > 0:
                    witnesses.append([s.command, n])
            yield {
                "seq": r.source,
                "before_attempt_ns": r.attempt - r.requested,
                "acquisition_ns": r.acquired - r.attempt,
                "inside_ns": r.point - r.acquired,
                "send_overlap_ns": sum(n for _, n in witnesses),
                "commands": witnesses,
            }


def batches(root):
    for batch, name in (("cpu", "all"), ("load", "full"), ("load", "motion")):
        base = root / f"m2-goal-p0{batch}-20261220"
        with (base / (name + ".csv")).open() as f:
            for r in csv.DictReader(f):
                path = base / r["trial"] / "host.bin"
                rows = host.decode(path.read_bytes())
                yield {
                    "path": str(path.relative_to(root)),
                    "events": list(overlaps(rows)),
                }


if __name__ == "__main__":
    for record in batches(Path(__file__).resolve().parents[1] / "runs"):
        print(json.dumps(record))
