"""Compare three simulator tail policies without discarding unsent or late work."""

import argparse
import csv
import json
import sys
from collections import defaultdict
from pathlib import Path

import m2_stream_review as stream
from m2_host_timing import AFTER_STOP, REJECTED, TX, decode, require

POLICIES = ("separate", "pressure", "always")


def check_schedule(rows):
    """Reject duplicates, missing conditions, overlap and accidental fixed order."""
    expected = [
        (report, slot + 1, case, rate, policy)
        for report in (149, 150)
        for slot in range(3)
        for case in (("baseline", "down") if report == 149 else ("down",))
        for rate in (1000000, 2000000)
        for policy in POLICIES[slot:] + POLICIES[:slot]
    ]
    require([key for key, _, _ in rows] == expected, "tail cycle order")
    end = 0
    for _, start, stop in rows:
        require(end < start < stop, "overlapping tail trials")
        end = stop


def inspect(folder):
    result = stream.review(folder)
    data = json.loads((folder / "read.json").read_bytes())
    report = result["pause_report"]
    slot, policy = folder.parent.name.split("-")
    require(
        int(folder.parent.parent.name) == report
        and policy == result["tail_policy"]
        and folder.name == f"{result['rate']}-{result['case']}"
        and result["diag_slot"] == 150
        and result["hold"] == (65 if result["case"] == "down" else 0)
        and data["trigger_seq"] == 3033
        and not result["hardware_clearance"],
        "tail trial identity",
    )
    files = {
        k: (folder / k).read_bytes() for k in ("pace.log", "mcu.csv.ack", "host.bin")
    }
    rows = decode(files["host.bin"])
    late = [r for r in rows if r.kind == TX and r.unsafe == AFTER_STOP]
    require(
        [r.ordinal for r in late] == data["rejected_after_stop"]
        and all(r.outcome == REJECTED and not r.begin and not r.end for r in late),
        "post-stop transmit",
    )
    events = defaultdict(list)
    for name, *fields in csv.reader((folder / "mcu.csv").read_text().splitlines()):
        events[name].append(tuple(map(int, fields)))
    groups = defaultdict(list)
    for row in events["try"]:
        a = stream.Attempt(*row)
        groups[a.seq, a.channel].append(a)
    matched = json.loads((folder / "joint.json").read_bytes())["join"]["matched"]
    key = (report, int(slot), result["case"], result["rate"], policy)
    clocks = data["clocks"]
    takes = {r[1]: r[0] for r in events["tick"]}
    samples = {r[1]: r[2] for r in events["tick"]}
    observations = []
    for seq, ok, merged in events["tail"]:
        if not 3000 <= seq <= 3063:
            continue
        timing = stream.tail_timing(files, data, events, groups, seq)
        trace = stream.diagnostic_followup(rows, matched, seq, True)
        lower = upper = None
        if trace["followup_status"] == "taken":
            (reply,) = [m for m in matched if m["source"] == seq]
            received = samples[seq] + reply["mcu_rx_age_us"]
            require(
                takes[reply["tick"]]
                <= received + reply["write_to_take_us"]
                <= samples[reply["tick"]],
                "command take clock",
            )
            if seq + 1 in takes:
                # The loop start and sensor sample bound the actual command take.
                lower = takes[seq + 1] - received
                upper = samples[seq + 1] - received
        observations.append(
            dict(
                report=report,
                rotation=slot,
                case=result["case"],
                rate=result["rate"],
                policy=policy,
                source=seq,
                target=int(seq == result["diag_tick"]),
                diag_ok=ok,
                merged=merged,
                next_take_lower_us=lower,
                next_take_upper_us=upper,
                **timing,
                **trace,
            )
        )
    require(
        sum(o["target"] for o in observations) == 1
        and len(observations)
        == sum(result[k] for k in ("tail_shared", "tail_separate", "tail_rejected")),
        "tail diagnostic coverage",
    )
    return (key, clocks["start"], clocks["returned"]), observations, len(late)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    root = parser.parse_args().root
    trials = sorted(
        (inspect(f.parent) for f in root.glob("*/*/*/read.json")),
        key=lambda trial: trial[0][1],
    )
    check_schedule([row for row, _, _ in trials])
    writer = csv.DictWriter(sys.stdout, fieldnames=list(trials[0][1][0]))
    writer.writeheader()
    for _, observations, _ in trials:
        writer.writerows(observations)
    print(
        f"{len(trials)} trials, {sum(n for _, _, n in trials)} post-stop rejections",
        file=sys.stderr,
    )


if __name__ == "__main__":
    main()
