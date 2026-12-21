"""Sensitivity replay only. No device access or measured clock bounds."""

import argparse
import csv
import os
import sys
from pathlib import Path

from m2_host_timing import require
from m2_progress_probe import SourceProgress
from m2_source_deadline import LIMIT_US, windows

SCALE = 1_000_000


def replay(rows, gate, rate_ppm, slow_ppm, outbound_us, inbound_us):
    """Synthetic constant observer rate relative to worker and fixed path delays.

    Keep the captured worker timeline unchanged. Send the challenge before
    take, receive it at take and return the result only after commit. Fail
    the schedule rather than quietly overlapping outstanding challenges.
    """
    rate = SCALE + rate_ppm
    require(rate > 0 and min(outbound_us, inbound_us) >= 0, "clock simulation")
    source = probe = None
    count = late = worst = 0
    stop = "end"
    stopped_at = slack_us = None
    for tick, take, commit, seq, sample in rows:
        if tick == gate["trip"]:
            break
        if seq and (gate["mode"] != 1 or tick <= 3036):
            source = sample
        if source is None:
            continue
        issue = (take - outbound_us) * 1000 * rate // SCALE
        receipt = (commit + inbound_us) * 1000 * rate // SCALE
        if probe is None:
            probe = SourceProgress(1, issue, LIMIT_US * 1000, slow_ppm=slow_ppm)
        if issue < probe.now:
            stop = "overlap"
            stopped_at = tick
            break
        key = probe.issue(issue)
        if not key or not probe.complete(
            receipt, *key, True, source_ns=source * 1000, checked_ns=commit * 1000
        ):
            require(probe.fault == "expired", "unexpected clock fault")
            # The worker's last accepted source, evaluated when the
            # observer stops. Do not count return transit as worker age
            # for an issue failure: no new challenge was sent.
            if not key:
                slack_us = probe.source // 1000 + LIMIT_US - (take - outbound_us)
            else:
                slack_us = source + LIMIT_US - (commit + inbound_us)
            stop = "issue" if not key else "reply"
            stopped_at = tick
            break
        # First whole worker nanosecond where observer reaches its deadline.
        deadline_ns = (probe.due * SCALE + rate - 1) // rate
        excess = deadline_ns - (source + LIMIT_US) * 1000
        if rate_ppm >= -slow_ppm:
            require(excess <= 0, "late within declared rate bound")
        count += 1
        late += int(excess > 0)
        worst = max(excess, worst)
    return {
        "rate_ppm": rate_ppm,
        "slow_ppm": slow_ppm,
        "out_us": outbound_us,
        "in_us": inbound_us,
        "accepted": count,
        "late": late,
        "max_late_ns": worst,
        "stop": stop,
        "stopped_at": stopped_at,
        "slack_us": slack_us,
    }


def scan(root, fw):
    for trial, rows, gate in windows(root, fw):
        for rate in (-1000, 0, 1000):
            for bound in (0, 1000):
                for out, back in (
                    (0, 0),
                    (0, 1000),
                    (0, 3000),
                    (0, 4000),
                    (4000, 0),
                    (2000, 2000),
                ):
                    yield dict(
                        trial=trial,
                        mode=gate["mode"],
                        **replay(rows, gate, rate, bound, out, back),
                    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    args = parser.parse_args()
    results = list(scan(args.root, Path(os.environ["M2_SUPERVISOR_FW"])))
    writer = csv.DictWriter(sys.stdout, fieldnames=list(results[0]))
    writer.writeheader()
    writer.writerows(results)
