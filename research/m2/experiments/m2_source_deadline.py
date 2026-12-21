"""Offline stall at every successful simulated commit, with ideal challenge delivery."""

import argparse
import csv
import json
import os
import sys
import tempfile
from pathlib import Path

import m2_tail_exit as review
from m2_host_timing import require
from m2_progress_probe import Progress, SourceProgress

LIMIT_US = 75_000


def compare(rows, gate):
    """Use take as challenge issue and commit as instantaneous check and reply.

    A stall *after* each reply leaves the preceding deadline unchanged. No
    assertion that a real clock, observer, power switch or support will respond.
    """
    source = None
    prior = None
    previous_due = None
    for tick, take, commit, seq, sample in rows:
        if tick == gate["trip"]:
            break
        if seq and (gate["mode"] != 1 or tick <= 3036):
            source = sample
        if source is None:
            continue
        if prior is None:
            plain = Progress(1, take * 1000, LIMIT_US * 1000)
            bounded = SourceProgress(1, take * 1000, LIMIT_US * 1000)
        issue, reply = take * 1000, commit * 1000
        key = plain.issue(issue)
        require(key and plain.complete(reply, *key, True), "progress timeout")
        due = (source + LIMIT_US) * 1000
        require(issue <= reply < due, "commit outside source lifetime")
        key = bounded.issue(issue)
        if not key or not bounded.complete(
            reply, *key, True, source_ns=source * 1000, checked_ns=reply
        ):
            require(bounded.fault == "expired", "invalid probe")
            yield {
                "tick": tick,
                "early_trip": True,
                "extra_us": None,
                "margin_us": None,
            }
            return
        require(bounded.due <= due <= plain.due, "deadline order")
        if prior == source:
            require(bounded.due <= previous_due, "old source extended deadline")
        previous_due = bounded.due
        prior = source
        yield {
            "tick": tick,
            "early_trip": False,
            "extra_us": (plain.due - due) // 1000,
            "margin_us": (due - bounded.due) // 1000,
        }


def windows(root, fw):
    schedule = []
    with tempfile.TemporaryDirectory() as tmp:
        exe = review.compile_gate(Path(tmp), fw)
        for path in sorted(root.glob("*/*/*/read.json")):
            folder = path.parent
            meta, _, _ = review.cycle.inspect(folder)
            schedule.append(meta)
            events = list(csv.reader((folder / "mcu.csv").read_text().splitlines()))
            frozen = review.consume.decode(
                json.loads((folder / "blocks.json").read_bytes())[2]
            )
            rows = review.window_rows(frozen, events)
            for gate in review.replay(exe, frozen, events):
                yield str(folder.relative_to(root)), rows, gate
    review.cycle.check_schedule(sorted(schedule, key=lambda r: r[1]))


def run(root, fw):
    for trial, rows, gate in windows(root, fw):
        for point in compare(rows, gate):
            yield dict(trial=trial, mode=gate["mode"], **point)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    args = parser.parse_args()
    results = list(run(args.root, Path(os.environ["M2_SUPERVISOR_FW"])))
    writer = csv.DictWriter(sys.stdout, fieldnames=list(results[0]))
    writer.writeheader()
    writer.writerows(results)
