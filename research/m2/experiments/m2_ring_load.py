"""C3-only, isolated event-storage experiment. No firmware or board access."""

import gc
import json
import struct
import sys
import threading
import time
from collections import Counter
from pathlib import Path
from unittest.mock import patch

import m2_c3_stream as stream
from m2_luwu_concurrent import check, rows
from m2_trace_ring import Ring, pack, unpack

COUNT = 3400
BASE = 1800
ORDER = ("plain", "packed", "packed", "plain")
THRESHOLD = (2000, 10, 10)


def source(count):
    seed = rows(BASE)
    step = seed[-1]["sample_us"] - seed[0]["sample_us"] + 10000
    out = []
    for i in range(count):
        r = seed[i % BASE].copy()
        r["seq"] += BASE * (i // BASE)
        for key in ("sample_us", "imu_us"):
            r[key] += step * (i // BASE)
        out.append(r)
    return out


def same(left, right):
    if type(left) is not type(right):
        return False
    if type(left) is dict:
        return tuple(left) == tuple(right) and all(
            same(left[k], right[k]) for k in left
        )
    if type(left) in (list, tuple):
        return len(left) == len(right) and all(
            same(a, b) for a, b in zip(left, right, strict=True)
        )
    if type(left) is float:
        return struct.pack("<d", left) == struct.pack("<d", right)
    return left == right


class Monitor(stream.Mailbox):
    def __init__(self, mode):
        super().__init__()
        self.mode = mode
        self.intervals = []
        self.pending = None

    def gc_event(self, phase, info):
        now = time.monotonic_ns()
        if phase == "start":
            self.pending = (
                info["generation"],
                now,
                threading.get_native_id(),
                len(self.owner.trace_events),
            )
        else:
            self.intervals.append([*self.pending, now, info["collected"]])
            self.pending = None

    def watch(self, lease):
        super().watch(lease)
        (self.owner,) = [x for x in vars(lease).values() if hasattr(x, "trace_events")]
        if self.mode == "packed":
            self.owner.trace_events = Ring(self.owner.trace_events)
        check(gc.isenabled() and gc.get_threshold() == THRESHOLD, "GC setting")
        gc.collect(2)
        gc.callbacks.append(self.gc_event)

    def finish(self):
        events = self.owner.trace_events
        check(
            not self.pending and not self.owner.last_error and gc.isenabled(),
            "incomplete run",
        )
        check(events.maxlen == 6000, "capacity")
        packed = (
            sum(type(e) is bytes for e in events._data) if self.mode == "packed" else 0
        )
        snapshot = list(events)
        check(
            len(snapshot) == len(events)
            and same(snapshot, list(reversed(events))[::-1]),
            "event order",
        )
        check(all(same(x, unpack(pack(x))) for x in snapshot), "round trip")
        return {
            "storage": self.mode,
            "threshold": THRESHOLD,
            "gc": self.intervals,
            "packed": packed,
            "retained": len(snapshot),
            "kinds": dict(Counter(x["kind"] for x in snapshot)),
            "last": snapshot[-1]["kind"],
            "version": sys.version.split()[0],
        }


def worker(root, output, mode):
    check(
        mode in ORDER and not any(f.stem in sys.modules for f in root.glob("*.py")),
        "worker",
    )
    monitor = Monitor(mode)
    previous = gc.get_threshold()
    try:
        gc.set_threshold(*THRESHOLD)
        with patch.object(stream, "rows", source), patch.object(stream, "COUNT", COUNT):
            record, raw = stream.exercise(root, "lite", False, mailbox=monitor)
            check(gc.get_threshold() == THRESHOLD, "changed GC")
    finally:
        if monitor.gc_event in gc.callbacks:
            gc.callbacks.remove(monitor.gc_event)
        gc.set_threshold(*previous)
    # Check restoration before any export.
    check(
        gc.get_threshold() == previous and monitor.gc_event not in gc.callbacks,
        "GC leak",
    )
    record["storage_probe"] = monitor.finish()
    (output / "record.json").write_text(json.dumps(record))
    (output / "trace.bin").write_bytes(raw)


if __name__ == "__main__":
    base = Path(sys.argv[1])
    base.mkdir()
    for i, mode in enumerate(ORDER):
        print(i, mode, flush=True)
        stream.run(base / f"{i}-{mode}", "lite", False, measure=True, storage=mode)
