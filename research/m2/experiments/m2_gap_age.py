"""Compare publication holes with simulated authority, never grant motion.

The archive is DISARM. The guard is replayed with synthetic tickets and
original timestamps. No inferred output between the recorded checkpoints.
"""

import argparse
import json
import tempfile
from pathlib import Path

if __package__:
    from . import m2_output_timer as timer
else:
    import m2_output_timer as timer

replay = timer.replay
require = replay.require


def classify(first, rows, missing, events):
    """Independently check both bases, including the retiring one on handoff."""
    checks = {tick: (at, due) for tick, at, due in events}
    require(len(checks) == len(events), "repeated output")
    stamps = {2999: first}
    basis = None
    timeline = []
    for tick, (_, _, sample, check, packets) in enumerate(rows, 3000):
        for _, _, frame, stamp in packets:
            require(
                frame not in missing and stamps.get(frame) == stamp,
                "unpublished source",
            )
        previous = basis
        if packets:
            basis = packets[-1][2]
        stamps[tick] = sample
        old = None if previous is None else check - stamps[previous]
        age = None if basis is None else check - stamps[basis]
        output = checks.pop(tick, None)
        if output is not None:
            require(
                basis is not None
                and len(packets) <= 1
                and output[0] == check
                and 0 <= age < 75000
                and (old is None or 0 <= old < 75000)
                and output[1] == min(stamps[basis] + 75000, sample + 20001)
                and check < output[1],
                "expired or ambiguous grant",
            )
        timeline.append(
            {
                "tick": tick,
                "publication_missing": tick in missing,
                "old_frame": previous,
                "old_age_us": old,
                "selected_frame": basis,
                "selected_age_us": age,
                "new_commands": [p[1] for p in packets],
                "guard_permitted": output is not None,
            }
        )
    require(not checks, "unknown output")
    return timeline


def review(exe, folder):
    # Use the exact publication set already paired to the last retry and
    # to each MCU tick by stream.review. Do not fill holes from later data.
    verified = {}
    result = replay.stream.review(folder, inputs=verified)
    first, rows, joint = replay.verified_batches(verified)
    host = replay.stream.host
    sent = [r for r in verified["rows"] if r.outcome == host.SENT]
    published = {r.source for r in verified["rows"] if r.outcome == host.PUBLISHED}
    missing = set(range(3000, 3064)) - published
    require(
        len(missing) == result["lost"] and all(r.source not in missing for r in sent),
        "dispatch from gap",
    )
    (phase, stop, reason, blocked, checks), events = timer.schedule(exe, first, rows)
    timeline = classify(first, rows, missing, events)
    require(
        not reason
        or all(not r["guard_permitted"] for r in timeline if r["tick"] >= stop),
        "restart after refusal",
    )
    require(reason or len(events)==64, "partial clean replay")
    prior = [r["old_age_us"] for r in timeline if r["old_frame"] is not None]
    incoming = [m["adopt_age_us"] for m in joint["matched"] if not m["overwritten"]]
    return {
        "folder": str(folder),
        "rate": result["rate"],
        "case": result["case"],
        "pause_ms": result["hold"],
        "missing": sorted(missing),
        "reason": reason,
        "phase": phase,
        "stop_tick": stop if reason else None,
        "first_command": joint["matched"][0]["command"],
        "outputs": len(events),
        "blocked": blocked,
        "post_checks": checks,
        "overwritten": result["overwritten"],
        "expired_old": sum(v >= 75000 for v in prior),
        "max_old_us": max(prior),
        "expired_adopted": sum(v >= 75000 for v in incoming),
        "max_permitted_age_us": max(
            (
                max(r["old_age_us"] or 0, r["selected_age_us"])
                for r in timeline
                if r["guard_permitted"]
            ),
            default=None,
        ),
        "timeline": timeline,
        "hardware_clearance": False,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folders", nargs="+", type=Path)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as tmp:
        exe = Path(tmp) / "replay"
        replay.build(exe)
        for folder in args.folders:
            print(json.dumps(review(exe, folder), allow_nan=False))
