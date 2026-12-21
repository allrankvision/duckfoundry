"""Reconstruct an archived tail in a shadow fixture. All costs are local."""

import json
import threading
import time
from collections import deque
from statistics import median
from types import SimpleNamespace

from m2_export_probe import archive, compact, exporter
from m2_export_ring import SCAN, extract, freeze
from m2_stock_window import interval, require


def replay():
    code, (a, b) = archive()
    lock = threading.RLock()
    # Exercise the pinned export's row projection. Keep this clock separate
    # from the archived Linux stamps; no export completion time was recorded.
    payload, _ = exporter(code, a, lock)()
    require(payload == compact(a), "export changed")
    source = json.loads(payload)
    anchor = source["setup"]["events"][-1]
    events = b["setup"]["events"]
    i = events.index(anchor)
    truth = events[i:]
    expected = interval(truth)
    raw = b["raw"]
    history = deque([{"kind": "tick"}] * 6000, maxlen=6000)
    history.extend(source["setup"]["events"])
    # Synthetic non-feedback load between archived rows. Do not infer
    # scheduler events or original ring occupancy from this fixture.
    for event in truth[1:]:
        history.extend(({"kind": "tick"}, {"kind": "submit"}, event))
    controller = SimpleNamespace(
        lock=lock,
        mode=raw["mode"],
        arm_pending=raw["arming"],
        trace_session=b["setup"]["session"],
        trace_epoch=events[-1]["epoch"],
        feedback=SimpleNamespace(seq=raw["mcu_seq"]),
        received=raw["received"],
        loop_missed=raw["loop_missed"],
        bad_frames=raw["bad_frames"],
        gaps=raw["sequence_gaps"],
        trace_events=history,
    )
    timings = []
    clock = time.monotonic_ns
    for _ in range(32):
        frozen = freeze(controller)
        report = extract(source, frozen)
        checked = clock()
        body = compact(report)
        done = clock()
        _, locked, copied, released = report["freeze_ns"]
        timings.append([copied - locked, checked - released, done - checked])
        require(
            report["scanned"] == SCAN
            and report["summary"] == expected
            and report["frames"] == [[r[k] for k in report["fields"]] for r in truth],
            "replay mismatch",
        )
    return {
        "hardware_clearance": False,
        "report": report,
        "bytes": len(body),
        "timings_ns": timings,
        "median_us": {
            k: median(col) / 1000
            for k, col in zip(
                ("inside_lock", "validation", "encode"),
                zip(*timings, strict=True),
                strict=True,
            )
        },
    }


if __name__ == "__main__":
    print(json.dumps(replay(), allow_nan=False))
