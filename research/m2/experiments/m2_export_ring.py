"""Offline stock-controller adapter. Snapshot existing references, no RX writes.

The last passive export supplies an immutable anchor. Take bounded copies
before encoding and optionally after recovery. Validate outside the controller lock and before
emitting compact diagnostic rows. No HTTP endpoint or hardware clearance.
"""

import json
import time
from itertools import islice, pairwise

from m2_export_probe import compact
from m2_stock_window import IDS, MOD, interval, require, word

SCAN = 4096
FIELDS = ("seq", "sample_us", "command_seq", "rx_ns", "ns", "imu_us")
COUNTERS = ("received", "loop_missed", "bad_frames", "gaps")


def freeze(controller):
    clock = time.monotonic_ns
    requested = clock()
    with controller.lock:
        locked = clock()
        require(
            controller.mode == "shadow" and controller.arm_pending is False,
            "not shadow",
        )
        session = controller.trace_session
        epoch = controller.trace_epoch
        counts = tuple(getattr(controller, k) for k in COUNTERS)
        seq = controller.feedback.seq
        tail = list(islice(reversed(controller.trace_events), SCAN))
        copied = clock()
    return session, epoch, counts, seq, tail, (requested, locked, copied, clock())


def extract(snapshot, frozen, *, completed_ns=None):
    session, epoch, counts, seq, tail, marks = frozen
    view = snapshot["setup"]
    raw = snapshot["raw"]
    anchor = view["events"][-1]
    require(
        session
        and session == view["session"]
        and view["motor_ids"] == list(IDS)
        and epoch == anchor["epoch"]
        and anchor["seq"] == raw["mcu_seq"]
        and raw["enabled"] is False
        and raw["arming"] is False
        and raw["mode"] == "shadow",
        "anchor identity",
    )
    bases = (
        raw["received"],
        raw["loop_missed"],
        raw["bad_frames"],
        raw["sequence_gaps"],
    )
    require(
        all(type(x) is int and x >= 0 for x in (*bases, *counts)), "invalid counters"
    )
    n = counts[0] - bases[0]
    require(
        word(seq)
        and 0 < n < SCAN
        and n == (seq - anchor["seq"]) % MOD
        and counts[1] >= bases[1]
        and counts[2:] == bases[2:],
        "counter discontinuity",
    )
    rows = []
    for event in tail:
        if event["kind"] != "feedback":
            continue
        rows.append(event)
        if event["seq"] == anchor["seq"]:
            break
    require(
        len(rows) == n + 1
        and rows[0]["seq"] == seq
        and json.dumps(
            {k: rows[-1][k] for k in anchor}, allow_nan=False, sort_keys=True
        )
        == json.dumps(anchor, allow_nan=False, sort_keys=True),
        "anchor or tail missing",
    )
    rows.reverse()
    if completed_ns is not None:
        require(
            type(completed_ns) is int
            and anchor["ns"]
            <= completed_ns
            < rows[-1]["rx_ns"]
            <= rows[-1]["ns"]
            <= marks[1],
            "no feedback after export",
        )
    return {
        "completed_ns": completed_ns,
        "hardware_clearance": False,
        "session": session,
        "epoch": epoch,
        "freeze_ns": marks,
        "scanned": len(tail),
        "loop_missed_delta": counts[1] - bases[1],
        "summary": interval(rows),
        "fields": FIELDS,
        "frames": [[r[k] for k in FIELDS] for r in rows],
    }


def retain_anchor(content, encode):
    """Return original response bytes and a private, bounded anchor copy."""
    raw = content["raw"]
    keys = (
        "mode",
        "enabled",
        "arming",
        "received",
        "loop_missed",
        "sequence_gaps",
        "bad_frames",
        "mcu_seq",
    )
    setup = content["setup"]
    anchor = {
        "raw": {k: raw[k] for k in keys},
        "setup": {
            "session": setup["session"],
            "motor_ids": setup["motor_ids"],
            "events": [setup["events"][-1]],
        },
    }
    saved = json.loads(json.dumps(anchor, allow_nan=False))
    return encode(content), saved


class DeferredTail:
    """Hold one stock projection. Feedback values are immutable after append.

    Serialize the small mutable envelope immediately. The pinned controller
    creates private projection dictionaries and does not mutate feedback arrays.
    """

    def __init__(self, content, *, chunked):
        setup = content["setup"]
        require(
            list(content)[-1:] == ["setup"] and list(setup)[-1:] == ["events"],
            "unexpected tail layout",
        )
        rows = setup["events"]
        require(0 < len(rows) <= 1280, "tail size")
        self.rows = tuple(rows)
        self.header, self.anchor = retain_anchor(
            content, lambda obj: compact(obj | {"setup": setup | {"events": []}})
        )
        require(self.header.endswith(b"[]}}"), "unexpected tail layout")
        self.chunked = chunked

    def clear(self):
        self.rows = ()
        self.header = b""
        self.anchor = None

    def encode(self, active):
        require(self.rows, "released tail")
        out = bytearray(self.header[:-3])
        stride = 32 if self.chunked else len(self.rows)
        for i in range(0, len(self.rows), stride):
            if i:
                time.sleep(0.00005)
                out.extend(b",")
            active()
            out.extend(compact(self.rows[i : i + stride])[1:-1])
        out.extend(b"]}}")
        active()
        return bytes(out)


def through_encoding(snapshot, first, frozen):
    """Re-read from the same anchor, not from the last frame before encoding."""
    last = extract(snapshot, frozen, completed_ns=first["completed_ns"])
    prefix = first["frames"]
    start, end = first["encode_start_ns"], first["completed_ns"]
    require(
        first["anchor_ready_ns"]
        <= first["freeze_ns"][-1]
        <= start
        <= end
        <= last["freeze_ns"][0],
        "encoding clock order",
    )
    require(
        last["frames"][: len(prefix)] == prefix
        and last["loop_missed_delta"] >= first["loop_missed_delta"],
        "changed pre-encode record",
    )
    # Keep both endpoints even if no callback ran while the encoder held the GIL.
    frames = last["frames"]
    gaps = [
        (b[3] - a[3], a[0], b[0])
        for a, b in pairwise(frames)
        if a[3] <= end and b[3] > start
    ]
    require(gaps, "uncovered encoding")
    peak, left, right = max(gaps)
    last.update(
        anchor_ready_ns=first["anchor_ready_ns"],
        encode_start_ns=start,
        before_freeze_ns=first["freeze_ns"],
        before_rows=len(prefix),
        before_loop_missed=first["loop_missed_delta"],
        encoding_rx_count=sum(start <= r[3] < end for r in frames),
        encoding_peak={"from_seq": left, "to_seq": right, "gap_ns": peak},
    )
    return last


def observe(controller, export, wait_for_recovery, *, after_encode=None):
    """One passive read per controller at a time. Never wait holding its lock.

    Deferred capture timestamps and response completion are distinct.
    The byte-only path is retained for offline comparisons.
    """

    def active():
        require(
            not controller.stop_event.is_set()
            and controller.mode == "shadow"
            and controller.arm_pending is False,
            "inactive observation",
        )

    with controller.lock:
        active()
        require(not getattr(controller, "_m2_observing", False), "observation busy")
        generation = controller.generation
        controller._m2_observing = True
    result = None
    try:
        result = export()
        require(
            after_encode is None or isinstance(result, DeferredTail),
            "expected deferred export",
        )
        completed = time.monotonic_ns()
        active()
        wait_for_recovery()
        active()
        frozen = freeze(controller)
        if isinstance(result, DeferredTail):
            snapshot = result.anchor
        elif isinstance(result, tuple):
            body, snapshot = result
        else:
            body = result
            snapshot = json.loads(body)
        report = extract(snapshot, frozen, completed_ns=completed)
        if isinstance(result, DeferredTail):
            report["anchor_ready_ns"] = completed
            report["encode_start_ns"] = time.monotonic_ns()
            body = result.encode(active)
            report["completed_ns"] = time.monotonic_ns()
            if after_encode is not None:
                active()
                after_encode()
                active()
                report = through_encoding(snapshot, report, freeze(controller))
        with controller.lock:
            active()
            require(
                generation == controller.generation
                and report["session"] == controller.trace_session
                and report["epoch"] == controller.trace_epoch,
                "observation changed",
            )
            return body, report
    finally:
        if isinstance(result, DeferredTail):
            result.clear()
        with controller.lock:
            controller._m2_observing = False
