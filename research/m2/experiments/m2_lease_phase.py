"""Equal-source shadow replay of single-file lease changes.

A serial driver sets the order around the receive/step boundary. It measures
service cost at that boundary, not the chance of a real scheduler collision.
Each child loads only one pinned application tree. No robot transport.
"""

import argparse
import json
import math
import statistics
import struct
import subprocess
import sys
import tempfile
import time
from collections import defaultdict
from pathlib import Path

import m2_lease_timing as builds
from m2_luwu_concurrent import NS, Sink, check, clock, frame, rows, summary

# Two polls per five 20 ms cycles. Rotate their positions across blocks.
LAYOUT = ("before", "none", "after", "none", "none")
PRIME = 6
SKIP = 25


class Shadow(Sink):
    def __init__(self, wire, source):
        super().__init__(wire, {r["sample_us"]: r["seq"] for r in source})
        self.packets = []

    def notify(self, method, data):
        super().notify(method, data)
        self.packets.append(data.hex())


def worker(path, arm, block, count):
    source = rows(PRIME + count * 2)
    with tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp) / "host"
        pins = builds.materialize(out, arm)
        sys.path.insert(0, str(out))
        import controller
        import motion_access
        import posture_controller
        import wire

        for module in (wire, motion_access, posture_controller, controller):
            check(Path(module.__file__).parent == out, "wrong staged module")
        sink = Shadow(wire, source)
        c = posture_controller.PostureController(sink, data_dir=tmp)
        lease = motion_access.MotionAccess(c)
        check(
            c.mode == "shadow" and c.lock is lease.lock, "shadow or shared lock missing"
        )
        events = []
        start = clock() + 3_000_000
        for i, row in enumerate(source):
            # Same echo index and age in both arms. No synthetic actuator targets.
            command = len(sink.calls)
            echo_age = (1 + (i - PRIME) % 2) * 10000 if command else 0xFFFFFFFF
            packet = frame(wire, row, command, echo_age)
            due = start + NS * i
            delay = due - clock()
            if delay > 0:
                time.sleep(delay / 1e9)
            entered = clock()
            c.receive(packet)
            received = clock()
            if i < PRIME or (i - PRIME) % 2 == 0:
                continue
            phase = LAYOUT[(len(events) + block) % len(LAYOUT)]
            if phase == "before":
                lease.tick(speech=False)
            step = clock()
            c.step()
            finished = clock()
            if phase == "after":
                lease.tick(speech=False)
            end = clock()
            check(
                len(sink.calls) == len(events) + 1
                and c.mode == "shadow"
                and not c.last_error,
                "control rejected",
            )
            number, stamp, sent = sink.calls[-1]
            events.append(
                [
                    phase,
                    number,
                    sink.due[stamp],
                    due,
                    entered,
                    received,
                    step,
                    sent,
                    finished,
                    end,
                    sink.packets[-1],
                ]
            )
            lease.tick_speech()
            c._keep_warm_idle()
        check(
            not sink.violations
            and not c.gaps
            and not c.bad_frames
            and c.received == len(source)
            and c.inferred == c.sent == count,
            "incomplete shadow replay",
        )
        builds.build.verify(out, pins)
        record = {
            "arm": arm,
            "block": block,
            "pins": pins,
            "start": start,
            "events": events,
            "hardware_clearance": False,
        }
        with path.open("x") as f:
            json.dump(record, f)


def run(root, count):
    rows(PRIME + 2 * count)
    root.mkdir()
    for i, order in enumerate(builds.ORDER):
        for arm in order:
            path = root / f"{i}-{arm}.json"
            code = (
                "import sys; sys.path.insert(0,sys.argv[1]); from pathlib import Path; "
                "from m2_lease_phase import worker; worker(Path(sys.argv[2]),sys.argv[3],int(sys.argv[4]),int(sys.argv[5]))"
            )
            with path.with_suffix(".log").open("xb") as log:
                subprocess.run(
                    [
                        sys.executable,
                        "-I",
                        "-B",
                        "-c",
                        code,
                        str(Path(__file__).resolve().parent),
                        path,
                        arm,
                        str(i),
                        str(count),
                    ],
                    stdout=log,
                    stderr=subprocess.STDOUT,
                    timeout=30 + count * 0.02,
                    check=True,
                )


def validate(record, source, arm, block, pins):
    check(
        record["arm"] == arm
        and record["block"] == block
        and record["pins"] == pins
        and record["hardware_clearance"] is False,
        "unbound replay",
    )
    events = record["events"]
    check(
        len(events) * 2 + PRIME == len(source) and len(events) > SKIP, "incomplete run"
    )
    previous = record["start"]
    result = []
    for i, event in enumerate(events):
        phase, seq, ref, due, entered, received, step, sent, finished, end, packet = (
            event
        )
        idx = PRIME + 2 * i + 1
        check(
            phase == LAYOUT[(i + block) % len(LAYOUT)]
            and seq == i + 1
            and ref == source[idx]["seq"],
            "phase or source",
        )
        check(
            all(type(v) is int for v in event[1:-1])
            and due == record["start"] + idx * NS
            and previous <= entered <= received <= step <= sent <= finished <= end,
            "event order",
        )
        previous = end
        raw = bytes.fromhex(packet)
        check(len(raw) == 80, "size")
        fields = struct.unpack("<4sIIIBBH15f", raw)
        check(
            fields[:7] == (b"DQC1", seq, source[idx]["sample_us"], 0, 0, 0, 0)
            and all(math.isfinite(v) for v in fields[7:]),
            "unsafe or stale output",
        )
        result.append(
            {
                "phase": phase,
                "bytes": raw,
                "service": sent - received,
                "control": sent - step,
                "scheduled": sent - due,
                "input": entered - due,
                "callback": received - entered,
                "poll": step - received
                if phase == "before"
                else end - finished
                if phase == "after"
                else None,
            }
        )
    return result


def compare(full, lite):
    deltas = [(a - b) / 1000 for a, b in zip(full, lite, strict=True)]
    return {
        "n": len(deltas),
        "median_gain_us": statistics.median(deltas),
        "faster": sum(v > 0 for v in deltas),
        "worst_gain_us": min(deltas),
        "best_gain_us": max(deltas),
    }


def review(root, count):
    source = rows(PRIME + 2 * count)
    pins = {
        arm: builds.build.inventory(builds.sources(arm)) for arm in ("full", "lite")
    }
    pooled = defaultdict(lambda: defaultdict(list))
    blocks = []
    mismatch = []
    for block in range(len(builds.ORDER)):
        paired = {}
        for arm, inventory in pins.items():
            path = root / f"{block}-{arm}.json"
            paired[arm] = validate(
                json.loads(path.read_text()), source, arm, block, inventory
            )
        local = defaultdict(lambda: defaultdict(list))
        for i, (a, b) in enumerate(zip(paired["full"], paired["lite"], strict=True)):
            if a["bytes"] != b["bytes"]:
                mismatch.append([block, i + 1])
            if i < SKIP:
                continue
            key = a["phase"]
            for arm, row in (("full", a), ("lite", b)):
                for name in (
                    "service",
                    "scheduled",
                    "control",
                    "input",
                    "callback",
                    "poll",
                ):
                    if row[name] is not None:
                        pooled[key][arm, name].append(row[name])
                local[key][arm].append(row["service"])
        blocks.append(
            {
                phase: compare(series["full"], series["lite"])
                for phase, series in local.items()
            }
        )
    report = {}
    for phase, series in pooled.items():
        item = {
            arm: {
                name: summary(v)
                for (variant, name), v in series.items()
                if variant == arm
            }
            for arm in pins
        }
        item["gain"] = compare(series["full", "service"], series["lite", "service"])
        for arm in pins:
            item[arm]["over75"] = sum(x >= 75_000_000 for x in series[arm, "scheduled"])
        report[phase] = item
    return {
        "phase": report,
        "blocks": blocks,
        "mismatch": mismatch,
        "compared": len(blocks) * count,
        "hardware_clearance": False,
    }


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("root", type=Path)
    p.add_argument("--count", type=int, default=325)
    p.add_argument("--review", action="store_true")
    args = p.parse_args()
    check(
        args.count > SKIP and args.count % len(LAYOUT) == 0,
        "whole layout cycles required",
    )
    if not args.review:
        run(args.root, args.count)
    print(json.dumps(review(args.root, args.count), indent=2))
