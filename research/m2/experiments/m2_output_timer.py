"""Offline event simulation. No device, assumed common continuous microsecond clock.

Only a committed output can replace a deadline. An ideal timer event occurs
even if there are no further control ticks. This does not implement a physical
interlock or model the actuator's response to an inhibit.
"""

import argparse
import json
import subprocess
import tempfile
from copy import copy
from pathlib import Path

if __package__:
    from . import m2_tick_replay as replay
else:
    import m2_tick_replay as replay

require = replay.require


class Timer:
    """One simulated owner, no implicit restart. Expiry wins equal timestamps."""

    def __init__(self):
        self.due = None
        self.last_tick = None
        self.now = 0
        self.stop = None

    def advance(self, now):
        require(type(now) is int and now >= self.now, "timer clock")
        self.now = now
        if self.stop is None and self.due is not None and now >= self.due:
            self.stop = self.due
        return self.stop is None

    def commit(self, tick, now, due):
        if not self.advance(now):
            return False
        if (
            type(tick) is not int
            or tick <= 0
            or (self.last_tick is not None and tick != self.last_tick + 1)
            or type(due) is not int
            or not now < due <= now + 20001
        ):
            self.stop = now
            return False
        self.last_tick = tick
        self.due = due
        return True


def schedule(exe, first, rows):
    out = subprocess.check_output(
        [exe, "--deadlines"],
        input=replay.batch_input(first, rows),
        text=True,
        timeout=5,
    ).splitlines()
    stage, tick, reason, blocked, checks = out.pop().split()
    result = stage, int(tick), int(reason), int(blocked), int(checks)
    require(result == replay.run_batches(exe, first, rows), "diagnostic changed guard")
    events = [tuple(map(int, line.split())) for line in out]
    basis = None
    expected = []
    for n, (_, _, sample, check, packets) in enumerate(rows, 3000):
        if n == int(tick) and stage != "end":
            break
        if packets:
            require(len(packets) == 1, "overwritten before stop")
            # Use the original full-width sample, not the low word on the wire.
            frame = packets[0][2]
            require(2999 <= frame < n, "source range")
            basis = first if frame == 2999 else rows[frame - 3000][2]
        if basis is not None:
            expected.append((n, check, min(basis + 75000, sample + 20001)))
    require(events == expected, "wrong timer deadline")
    return result, events


def receive_stop(rows, tick, blocked):
    """The replay counts only packets strictly after the triggering receive."""
    pos = tick - 3000
    require(
        0 <= pos < len(rows) and type(blocked) is int and blocked >= 0, "receive stop"
    )
    packets = rows[pos][-1]
    later = sum(len(r[-1]) for r in rows[pos + 1 :])
    index = len(packets) - 1 - (blocked - later)
    require(0 <= index < len(packets), "inconsistent blocked suffix")
    return packets[index]


def review(exe, folder):
    first, rows, _ = replay.batches(folder)
    (stage, tick, reason, blocked, _), events = schedule(exe, first, rows)
    if not events:
        require(reason != 0, "no active output")
        return {"trial": str(folder), "reason": reason, "outputs": 0}
    timer = Timer()
    replacements = []
    for n, check, due in events:
        if timer.due is not None and due > timer.due:
            # One delayed handoff at a time. Prior output remains responsible
            # until the receiver actually commits the replacement.
            replacements.append(timer.due - check)
            for delay in (-1, 0, 1):
                test = copy(timer)
                require(
                    test.commit(n, timer.due + delay, due) == (delay < 0),
                    "handoff boundary",
                )
        require(timer.commit(n, check, due), "missed prior deadline")
        frozen = copy(timer)
        require(frozen.advance(due - 1) and not frozen.advance(due), "timer boundary")
        require(
            not frozen.commit(n + 1, due + 1, due + 20000) and frozen.stop == due,
            "late renewal",
        )
    n, check, due = events[-1]
    record = {
        "trial": str(folder),
        "reason": reason,
        "outputs": len(events),
        "renewals": len(replacements),
        "minimum_handoff_us": min(replacements, default=None),
        "last_check_us": check,
        "due_us": due,
        "remaining_us": due - check,
        "fresh_75ms_extension_us": check + 75000 - due,
        "hardware_clearance": False,
    }
    if reason == 6:
        _, _, sample, finish, _ = rows[tick - 3000]
        if stage == "receive":
            detected, command, _, _ = receive_stop(rows, tick, blocked)
            record["trigger_command"] = command
        else:
            detected = {"sample": sample, "finish": finish}[stage]
        require(detected >= due, "unexpected earlier stop")
        record["detection_lag_us"] = detected - due
    return record


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folders", type=Path, nargs="+")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as td:
        exe = Path(td) / "timer"
        replay.build(exe)
        for folder in args.folders:
            print(json.dumps(review(exe, folder)))
