"""Offline M2C3 host replay with actual IdleClock, policy and lease workers.

The in-memory outlet allows only DISARM and cannot reach a board. No launcher,
reader, terminal handoff or service lifecycle is invoked.
"""

import argparse
import ast
import gc
import json
import subprocess
import sys
import tempfile
import threading
import time
from itertools import pairwise
from pathlib import Path

import m2_lease_timing as builds
from m2_luwu_concurrent import NS, ROOT, Sink, check, clock, frame, rows, summary

TRIAL = ROOT / "runs/m2-controller-20261219-p0-rt02/probe01"
REPORT = ROOT / "runs/m2-slot-pack-20261221/final-combined/report.json"
PIN = "f4af045b0968e3a982fa4db33e6aab53bfe1c4080eeb5bf0c7a7394ce89e9286"
COCKPIT = "posture_cockpit.py"


def reference():
    raw = REPORT.read_bytes()
    check(builds.build.sha(raw) == PIN, "unknown slot pack")
    return json.loads(raw)["guards"]["pins"]


def host_pair():
    import m2_bundle_rehearsal as bundle

    raw = (TRIAL / "transaction.json").read_bytes()
    check(bundle.sha(raw) == bundle.audit.TRANSACTION, "transaction changed")
    tx = json.loads(raw)
    patch = bundle.audit.backup(
        (TRIAL / "bench-files.tar.gz").read_bytes(),
        {k: tx["after"][k] for k in tx["names"]},
    )
    # This historical lease replay never runs a reader. Reconstruct its
    # original controller and timing dependencies, then verify all pins.
    host = bundle.host_files(
        patch, tx, segments=True, with_stages="slot", readout_wake=False
    )
    files = builds.sources("full")
    bundle.service_files({"python/" + k: v for k, v in files.items()}, host)
    before_wake = "8a671d34636b9db19e2da8e201dd1fb780e4ee31"
    for name in ("m2_host_timing.py", "m2_stop_lifecycle.py"):
        host[name] = subprocess.check_output(
            ["git", "show", f"{before_wake}:experiments/{name}"], cwd=ROOT
        )
    # Restore the simulation reader from the reviewed bundle revision.
    # A later change imports an optional simulation decoder absent in this tree.
    host["m2_router_pair.py"] = subprocess.check_output(
        [
            "git",
            "show",
            "019b6b1b171403f5bac98dee7280c293f66576be:experiments/m2_router_pair.py",
        ],
        cwd=ROOT,
    )
    pins = reference()
    result = {}
    for arm in ("full", "lite"):
        tree = builds.sources(arm) | host
        check(
            builds.build.inventory(tree)
            == pins[arm] | {COCKPIT: bundle.sha(host[COCKPIT])},
            "slot sources",
        )
        result[arm] = tree
    return result


def timer_class(raw):
    types = [
        t
        for t in ast.parse(raw).body
        if isinstance(t, ast.ClassDef) and t.name == "IdleClock"
    ]
    check(len(types) == 1, "wrong slot clock")
    scope = {"time": time, "threading": threading}
    source = ast.get_source_segment(raw.decode(), types[0])
    check(
        builds.build.sha(source.encode())
        == "2e7038d15e3afca82fa7bc1f36f9c5ca4b44e1f1995779d7875785651e935a36",
        "slot clock digest",
    )
    exec(  # noqa: S102 - only the hash-pinned class definition in this offline child
        compile(ast.Module(types, type_ignores=[]), "<pinned idle clock>", "exec"),
        scope,
    )
    return scope["IdleClock"]


class Outlet(Sink):
    def notify(self, method, data):
        owner = self.owner
        fb = owner.feedback
        check(
            owner.mode == "shadow"
            and not owner.arm_pending
            and fb
            and not fb.enabled
            and owner.lock._is_owned()
            and data
            == self.wire.encode_command(owner.seq, fb.sample_us, 0, fb.targets),
            "unexpected dispatch",
        )
        super().notify(method, data)


def worker(root, path, count, observe_gc):
    sys.path.insert(0, str(root))
    import controller
    import m2_host_timing
    import motion_access
    import posture_controller
    import wire

    for m in (controller, motion_access, posture_controller, wire, m2_host_timing):
        check(Path(m.__file__).parent == root, "module shadowed")
    sys.setswitchinterval(0.001)
    source = rows(count)
    due = {}
    sink = Outlet(wire, due)
    c = sink.owner = posture_controller.PostureController(
        sink, data_dir=str(root.parent)
    )
    timer = timer_class((root / COCKPIT).read_bytes())(c)
    c._m2_trace = trace = m2_host_timing.Trace(c.lock, 4 * count, owner=c)
    lease = motion_access.MotionAccess(c)
    check(c.mode == "shadow" and c.lock is lease.lock, "shadow lock")
    times = []
    tick = lease.tick

    def poll(**kwargs):
        a = clock()
        tick(**kwargs)
        times.append((a, clock()))

    lease.tick = poll
    policy = threading.Thread(target=c.run, name="policy50", daemon=True)
    start = clock() + 3_000_000
    due.update({r["sample_us"]: start + i * NS for i, r in enumerate(source)})
    workers = []
    collections = []

    def observe(phase, info):
        collections.append(
            (phase, info["generation"], clock(), threading.get_native_id())
        )

    if observe_gc:
        gc.callbacks.append(observe)
    try:
        for i, row in enumerate(source):
            left = due[row["sample_us"]] - clock()
            if left > 0:
                time.sleep(left / 1e9)
            last = sink.calls[-1] if sink.calls else None
            c.receive(
                frame(
                    wire,
                    row,
                    last[0] if last else 0,
                    (clock() - last[2]) // 1000 if last else 0xFFFFFFFF,
                )
            )
            if i == 5:
                timer.start()
                policy.start()
                lease.start()
                workers = [timer.thread, policy, lease.thread, lease.speech_thread]
        check(all(t.is_alive() for t in workers), "dead worker")
    finally:
        c.stop_event.set()
        lease.stop_event.set()
        timer.event.set()
        for t in workers:
            t.join(1)
            check(not t.is_alive(), "shutdown timeout")
    if observe_gc:
        gc.callbacks.remove(observe)
    check(
        not timer.error
        and not sink.violations
        and c.mode == "shadow"
        and not c.last_error
        and not c.bad_frames
        and not c.gaps
        and c.received == count
        and c.inferred > 0
        and c.sent == timer.sends == len(sink.calls) > 0,
        "failed clock run",
    )
    trace.export(path / "trace.bin")
    (path / "run.json").write_text(
        json.dumps(
            {
                "start": start,
                "timer": timer.stats(),
                **({"collections": collections} if observe_gc else {}),
                "poll": times,
                "calls": sink.calls,
                "missed": c.loop_missed,
                "inferred": c.inferred,
                "hardware_clearance": False,
            }
        )
    )


def run(root, count, *, observe_gc=False):
    root.mkdir()
    files = host_pair()
    for i, order in enumerate(builds.ORDER):
        for arm in order:
            path = root / f"{i}-{arm}"
            path.mkdir()
            pins = builds.build.inventory(files[arm])
            (path / "pins.json").write_text(json.dumps(pins))
            with tempfile.TemporaryDirectory() as tmp:
                out = Path(tmp) / "host"
                out.mkdir()
                for k, v in files[arm].items():
                    (out / k).write_bytes(v)
                builds.build.verify(out, pins)
                code = (
                    "import sys; sys.path.insert(0,sys.argv[1]); from pathlib import Path; "
                    "from m2_slot_concurrent import worker; worker(Path(sys.argv[2]),Path(sys.argv[3]),int(sys.argv[4]),sys.argv[5]=='1')"
                )
                with (path / "worker.log").open("xb") as log:
                    subprocess.run(
                        [
                            sys.executable,
                            "-I",
                            "-B",
                            "-c",
                            code,
                            str(Path(__file__).resolve().parent),
                            out,
                            path,
                            str(count),
                            str(int(observe_gc)),
                        ],
                        stdout=log,
                        stderr=subprocess.STDOUT,
                        timeout=30 + count * 0.01,
                        check=True,
                    )
                builds.build.verify(out, pins)


def collections_in_window(events):
    check(len(events) % 2 == 0, "unfinished collection")
    last = 0
    intervals = []
    for i in range(0, len(events), 2):
        start, gen, a, tid = events[i]
        stop, other, b, thread = events[i + 1]
        check(
            (start, stop) == ("start", "stop")
            and gen == other
            and gen in (0, 1, 2)
            and tid == thread
            and tid > 0
            and last <= a <= b,
            "invalid collection",
        )
        intervals.append((gen, a, b))
        last = b
    return intervals


def tail(rx, sample, record):
    spans = (
        collections_in_window(record["collections"])
        if "collections" in record
        else None
    )
    spikes = []
    for t in sample:
        if t.end - t.rx_ns < 1_000_000:
            continue
        published = rx[t.source].release_lo
        spikes.append(
            {
                "seq": t.source,
                "us": (t.end - t.rx_ns) / 1000,
                "publish_us": (published - t.rx_ns) / 1000,
                "poll_overlap": any(
                    a < t.end and b > t.rx_ns for a, b in record["poll"]
                ),
                "gc_us": None
                if spans is None
                else [
                    [g, (min(b, t.end) - max(a, t.rx_ns)) / 1000]
                    for g, a, b in spans
                    if a < t.end and b > t.rx_ns
                ],
            }
        )
    return {"spikes": spikes, "gc_n": len(spans) if spans is not None else None}


def verify(events, record, source):
    import m2_host_timing as trace

    check(
        record["hardware_clearance"] is False and record["inferred"] > 0, "bad record"
    )
    timer = record["timer"]
    rx = [e for e in events if e.kind == trace.RX]
    tx = [e for e in events if e.outcome == trace.SENT]
    check(
        len(rx) == len(source)
        and len(tx) == timer["sends"] == len(record["calls"]) > 0
        and not timer["error"],
        "count or worker",
    )
    start = record["start"]
    schedule = {}
    for i, (r, row) in enumerate(zip(rx, source, strict=True)):
        due = start + i * NS
        check(
            r.outcome == trace.PUBLISHED
            and r.source == row["seq"]
            and r.sample_us == row["sample_us"]
            and r.requested >= due - 1,
            "input mismatch",
        )
        schedule[r.source] = due
    # Both source opportunities must be inside the post-prime recording.
    first = (rx[50].source + 1) // 2
    last = (rx[-1].source - 1) // 2
    sample = []
    for i, (r, (cmd, stamp, at)) in enumerate(zip(tx, record["calls"], strict=True), 1):
        check(
            cmd == r.command == i and stamp == r.sample_us and r.begin <= at <= r.end,
            "unmatched send",
        )
        if first <= r.source // 2 <= last:
            sample.append(r)
    check(
        timer["first"] == tx[0].source // 2
        and timer["last"] == tx[-1].source // 2
        and timer["skipped"] == timer["last"] - timer["first"] + 1 - len(tx),
        "slot accounting",
    )
    slots = set(range(first, last + 1))
    used = {r.source // 2 for r in sample}
    check(sample and len(used) == len(sample) and used <= slots, "invalid slot")
    series = {
        "age": [r.end - r.rx_ns for r in sample],
        "scheduled": [r.end - schedule[r.source] for r in sample],
        "dispatch_lock": [r.acquired - r.attempt for r in sample],
        "interval": [b.point - a.point for a, b in pairwise(sample)],
        "poll": [
            b - a
            for a, b in record["poll"]
            if schedule[first * 2] <= a < schedule[last * 2 + 1]
        ],
    }
    counts = {
        "skipped": timer["skipped"],
        "whole_sends": len(tx),
        "interior": len(sample),
        "odd": sum(r.source % 2 for r in sample),
        "policy_missed": record["missed"],
        "obsolete_inference": timer["obsolete"],
        "over75": sum(x >= 75_000_000 for x in series["scheduled"]),
        "missing": sorted(slots - used),
    }
    counts["tail"] = tail({e.source: e for e in rx}, sample, record)
    return series, counts


def review(root, count):
    from m2_host_timing import decode

    source = rows(count)
    ref = reference()
    arms = {}
    cockpit = None
    for arm in ("full", "lite"):
        series = {}
        blocks = []
        for block in range(len(builds.ORDER)):
            folder = root / f"{block}-{arm}"
            log = (folder / "worker.log").read_text()
            check(
                not any(
                    token in log
                    for token in (
                        "Traceback",
                        "Exception in thread",
                        "[motion-access]",
                        "[speech-mouth]",
                    )
                ),
                "worker exception",
            )
            pins = json.loads((folder / "pins.json").read_text())
            if cockpit is None:
                cockpit = pins[COCKPIT]
            check(pins == ref[arm] | {COCKPIT: cockpit}, "package mismatch")
            values, n = verify(
                decode((folder / "trace.bin").read_bytes()),
                json.loads((folder / "run.json").read_bytes()),
                source,
            )
            n["p99_us"] = {key: summary(v)["p99"] for key, v in values.items()}
            blocks.append(n)
            for key, v in values.items():
                series.setdefault(key, []).extend(v)
        arms[arm] = {
            "blocks": blocks,
            "us": {key: summary(v) for key, v in series.items()},
            "counts": {
                k: sum(b[k] for b in blocks)
                for k in blocks[0]
                if k not in ("missing", "p99_us", "tail")
            },
            "missing": sum(len(b["missing"]) for b in blocks),
        }
    return {"arms": arms, "hardware_clearance": False, "ticks": count}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("--ticks", type=int, default=600)
    parser.add_argument("--review", action="store_true")
    parser.add_argument("--observe-gc", action="store_true")
    args = parser.parse_args()
    if not args.review:
        run(args.folder, args.ticks, observe_gc=args.observe_gc)
    print(json.dumps(review(args.folder, args.ticks), indent=2))
