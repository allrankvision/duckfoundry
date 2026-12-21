"""One-shot local role audit. No target transport or hardware scheduling changes."""

import contextlib
import hashlib
import itertools
import json
import statistics
import sys
import tempfile
import threading
import time
from pathlib import Path

import m2_luwu_concurrent as replay
from m2_luwu_host import lease_snapshot

ARCHIVE = replay.ROOT / "runs/m2-runtime-batch-20261221/onsite/inventory.json"
PIN = "ad6fd880c131350dc72dfa93fc5c7ba254cf32596425fcbe2d1aa5b040adf5bd"


def inventory():
    raw = ARCHIVE.read_bytes()
    replay.check(hashlib.sha256(raw).hexdigest() == PIN, "inventory changed")
    data = json.loads(raw)
    rows = data["application"]["cpu"]
    return {
        "sha256": PIN,
        "python": data["environment"]["python"],
        "cpu": rows,
        "unknown": sum(
            t["count"] for p in rows for t in p["threads"] if t["name"] == "unknown"
        ),
        "control_tid": None,
        "reason": "aggregate only, no worker to native ID binding",
    }


def summarize(events, snapshots):
    result = {}
    workers = set()
    ids = set()
    for role in ("control", "speech", "lease"):
        calls = events[role]
        replay.check(len(calls) >= 3, "insufficient calls")
        worker = calls[0][0]
        tid = worker.native_id
        replay.check(
            tid and tid not in ids and worker not in workers,
            "missing or shared identity",
        )
        replay.check(
            all(w is worker and native == tid for w, native, _ in calls),
            "worker changed or native ID mismatch",
        )
        ids.add(tid)
        workers.add(worker)
        gaps = [(b[2] - a[2]) / 1e6 for a, b in itertools.pairwise(calls)]
        result[role] = {
            "native_id": tid,
            "name": worker.name,
            "calls": len(calls),
            "median_ms": statistics.median(gaps),
            "lightweight_queries": snapshots.count(worker),
        }
    replay.check(
        result["control"]["lightweight_queries"] == 0
        and result["lease"]["lightweight_queries"] == result["lease"]["calls"]
        and set(snapshots) <= workers,
        "unexpected query callers",
    )
    return result


def audit():
    events = {role: [] for role in ("control", "speech", "lease")}
    snapshots = []

    def observe(frame, event, arg):
        if event != "call":
            return
        code = frame.f_code
        if code is lease_snapshot.__code__:
            snapshots.append(threading.current_thread())
            return
        if code.co_name not in ("step", "tick", "tick_speech"):
            return
        motion = sys.modules["motion_access"].MotionAccess
        if code is sys.modules["posture_controller"].PostureController.step.__code__:
            if (
                frame.f_back.f_code
                is not sys.modules["controller"].Controller.run.__code__
            ):
                return
            role = "control"
        elif code is motion.tick_speech.__code__:
            role = "speech"
        elif code is motion.tick.__code__:
            role = "lease"
        else:
            return
        events[role].append(
            (threading.current_thread(), threading.get_native_id(), time.monotonic_ns())
        )

    with tempfile.TemporaryDirectory() as folder:
        output = Path(folder) / "lite"
        previous = threading.getprofile()
        interval = sys.getswitchinterval()
        try:
            threading.setprofile(observe)
            with contextlib.redirect_stdout(sys.stderr):
                replay.measure(output, "lite", 150)
        finally:
            threading.setprofile(previous)
            sys.setswitchinterval(interval)
        source = json.loads((output / "result.json").read_text())
    return {
        "archive": inventory(),
        "local_shadow": summarize(events, snapshots),
        "source_pins": source["pins"],
        "trace": replay.DIGEST,
        "feedback_frames": 150,
        "clock": "local monotonic, profiled, not a scheduling benchmark",
        "hardware_clearance": False,
    }


if __name__ == "__main__":
    print(json.dumps(audit(), indent=2))
