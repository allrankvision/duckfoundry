"""Reconcile DISARM observations with a synthetic owner. Never issue tickets or I/O to a device."""

import argparse
import csv
import sys
import tempfile
from pathlib import Path

if __package__:
    from . import m2_echo_review as echo
    from . import m2_output_timer as timer
else:
    import m2_echo_review as echo
    import m2_output_timer as timer

require = echo.require


def classify(rows):
    """The archive takes the last packet. Do not infer continued guard authority."""
    basis = None
    empty = fresh = late = incoming = unknown = after = 0
    for _, _, _, check, packets in rows:
        old = basis is not None and check - basis >= 75000
        if packets:
            basis = packets[-1][3]
            require(0 < basis <= check, "invalid sample")
            stale = check - basis >= 75000
            incoming += stale
            if old:
                late += stale
                fresh += not stale
        elif old:
            empty += 1
        if basis is None:
            unknown += 1
        elif check - basis >= 75000:
            after += 1
    require(after == empty + incoming, "age partition")
    return {
        "no_packet": empty,
        "fresh_swap": fresh,
        "late_swap": late,
        "incoming": incoming,
        "after": after,
        "no_basis": unknown,
    }


def synthetic(rows, previous):
    """Only shift the simulated ticket counter, preserving frame IDs and MCU clocks."""
    commands = [p[1] for *_, batch in rows for p in batch]
    require(
        commands
        and commands[0] in (1, 2)
        and commands == list(range(commands[0], commands[0] + len(commands))),
        "counter discontinuity",
    )
    offset = commands[0] - 1
    require(previous == (offset, offset), "unverified prefix")
    return offset, [
        (*times, [(rx, c - offset, f, s) for rx, c, f, s in batch])
        for *times, batch in rows
    ]


def review(exe, folder, *, expiry=None):
    verified = {}
    record = echo.review(folder, inputs=verified)
    first, rows, _ = timer.replay.verified_batches(verified)
    ages = classify(rows)
    require(
        ages["no_packet"] + ages["fresh_swap"] + ages["late_swap"] == record["expired"]
        and ages["incoming"] == record["incoming_expired"],
        "archive mismatch",
    )
    (prefix,) = [
        tuple(map(int, r[5:7]))
        for r in csv.reader(verified["files"]["mcu.csv"].decode().splitlines())
        if r[0] == "tick" and int(r[2]) == 2999
    ]
    offset, shifted = synthetic(rows, prefix)
    original = timer.replay.run_batches(exe, first, rows)
    (phase, tick, reason, blocked, checks), events = timer.schedule(exe, first, shifted)
    if offset:
        require(
            original[:3]
            == ("receive", next(n for n, r in enumerate(rows, 3000) if r[-1]), 8),
            "expected strict order refusal",
        )
    else:
        require(
            original == (phase, tick, reason, blocked, checks), "inconsistent replay"
        )
    clock = timer.Timer()
    for event in events:
        require(clock.commit(*event), "missed committed deadline")
    delta = None
    if phase != "end":
        require(checks == 3063 - tick and clock.due is not None, "stop coverage")
        if phase == "receive":
            at = timer.receive_stop(shifted, tick, blocked)[0]
        else:
            require(phase in ("sample", "finish"), "stop phase")
            at = rows[tick - 3000][2 if phase == "sample" else 3]
        delta = at - clock.due
        if reason == 6:
            require(delta >= 0 and not clock.advance(at), "expiry before due")
            if expiry is not None:
                expiry.update(first=first, rows=shifted, due=clock.due, detected=at)
    return {
        "trial": str(folder),
        **ages,
        "offset": offset,
        "strict_reason": original[2],
        "phase": phase,
        "tick": tick,
        "reason": reason,
        "blocked": blocked,
        "checks": checks,
        "stop_minus_due_us": delta,
        "hardware_clearance": False,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folders", nargs="+", type=Path)
    folders = parser.parse_args().folders
    with tempfile.TemporaryDirectory() as tmp:
        exe = Path(tmp) / "owner"
        timer.replay.build(exe)
        results = [review(exe, folder) for folder in folders]
    writer = csv.DictWriter(sys.stdout, fieldnames=list(results[0]))
    writer.writeheader()
    writer.writerows(results)
