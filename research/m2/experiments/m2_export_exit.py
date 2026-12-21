"""Feed only the timing of the anonymous DISARM simulation to the pinned gate."""

import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

import m2_live_export_review as review
import m2_tail_exit
from m2_luwu_concurrent import check

CAUSES = {0: "none", 3: "expired", 4: "invalid", 7: "local"}


def inputs(data, periodic):
    origin = data["inputs"][0][1]
    sources = {
        r[1]: at for r, (_, at, _) in zip(data["rx"], data["takes"], strict=True)
    }
    messages = data["arrivals"]
    held = 0
    rows = []
    for (seq, at, echo), (frame, due, _, _) in zip(
        data["takes"], data["inputs"], strict=True
    ):
        check(seq == frame and due <= at, "tick identity")
        if periodic:
            at = due
        index = held
        while index < len(messages) and messages[index][2] <= at:
            index += 1
        check(periodic or index == echo, "wrong echo")
        number = source = 0
        if index != held:
            number, sample, _ = messages[index - 1]
            source = (sources[sample] - origin) // 1000 + 1
            check(number == index and sources[sample] <= at, "wrong source")
            held = index
        rows.append((seq, (at - origin) // 1000 + 1, number, source))
    return rows


def reference(rows):
    """Independent first-fault check in MCU microseconds, before any replacement."""
    opened = last = prior = previous = 0
    for i, (tick, at, seq, source) in enumerate(rows):
        if not opened:
            if not seq:
                continue
            check(0 < source <= at and at - source < 75000, "stale opening")
            opened = tick
        else:
            reason = 0
            if not 0 < at - previous <= 20000:
                reason = 7
            elif at - prior >= 75000:
                reason = 3
            elif seq and (seq != last + 1 or source <= prior or at - source >= 75000):
                reason = 4
            if reason:
                later = sum(bool(row[2]) for row in rows[i + 1 :])
                return (
                    opened,
                    tick,
                    reason,
                    7 if reason == 7 else 9,
                    last,
                    at,
                    at - prior,
                    later,
                )
        if seq:
            last, prior = seq, source
        previous = at
    check(opened, "no command")
    return (opened, 0, 0, 0, 0, 0, 0, 0)


def run(exe, cases):
    lines = []
    for rows in cases.values():
        lines.append(str(len(rows)))
        lines.extend(" ".join(map(str, row)) for row in rows)
    result = subprocess.run(
        [exe],
        input="\n".join(lines) + "\n",
        text=True,
        capture_output=True,
        check=True,
        timeout=20,
    )
    answer = {}
    for (key, rows), line in zip(
        cases.items(), result.stdout.splitlines(), strict=True
    ):
        actual = tuple(map(int, line.split()))
        check(actual == reference(rows), "gate disagreement " + key)
        opened, tick, reason, hard, last, at, age, later = actual
        answer[key] = {
            "opened": opened,
            "first_stop": tick or None,
            "why": CAUSES[reason],
            "hard": hard,
            "prior": last,
            "at_us": at,
            "prior_age_us": age,
            "later_rejected": later,
            "physical_off": "unknown",
            "hardware_clearance": False,
        }
    return answer


def replay(root, fw):
    tree = review.test.stream.slot.host_pair()["lite"]
    cases = {}
    for i, mode in enumerate(review.test.ORDER):
        path = root / f"{i}-{mode}"
        review.analyze(path, mode, tree)
        data = json.loads((path / "run.json").read_bytes())
        for k in ("actual", "periodic"):
            cases[path.name + "/" + k] = inputs(data, k == "periodic")
    with tempfile.TemporaryDirectory() as tmp:
        exe = m2_tail_exit.compile_gate(
            Path(tmp), fw, Path(__file__).with_suffix(".cpp")
        )
        return run(exe, cases)


if __name__ == "__main__":
    print(
        json.dumps(
            replay(Path(sys.argv[1]), Path(os.environ["M2_SUPERVISOR_FW"])),
            sort_keys=True,
        )
    )
