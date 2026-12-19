"""Offline continuity checks for two idle cursors and the pages between them.

No transport, actuator or clearance interface. A complete copy of a broken
recording is still useful. Keep its faults separate from missing archive pages.
"""

import json
from collections import Counter
from hashlib import sha256

from firmware.posture_journal import CAPACITY, PAGE_SIZE


def _require(condition, why):
    if not condition:
        raise ValueError(why)


def _uint(value, bits=64):
    return type(value) is int and 0 <= value < (1 << bits)


def cursor(c):
    _require(
        isinstance(c, dict)
        and type(c.get("schema")) is int
        and c["schema"] == 1
        and isinstance(c.get("session"), str)
        and c["session"].strip()
        and c.get("torque_off") is True,
        "idle cursor",
    )
    _require(
        all(_uint(c.get(k)) for k in ("floor", "end", "starts", "bad_frames"))
        and all(_uint(c.get(k), 32) for k in ("epoch", "seq"))
        and 0 < c["end"] - c["floor"] <= CAPACITY,
        "cursor counters",
    )
    return c


def preamble(before):
    return max(before["floor"], before["end"] - PAGE_SIZE)


def ranges(before, after):
    """Exclusive ends. The first page is captured before the trial."""
    cursor(before)
    cursor(after)
    _require(before["session"] == after["session"], "service restarted")
    _require(
        before["end"] < after["end"]
        and before["floor"] <= after["floor"]
        and before["starts"] <= after["starts"]
        and before["bad_frames"] <= after["bad_frames"],
        "cursor order",
    )
    _require(after["floor"] <= before["end"], "journal overrun")
    yield preamble(before), before["end"]
    for start in range(before["end"], after["end"], PAGE_SIZE):
        yield start, after["end"]


def validate_page(page, session, start, stop):
    _require(
        isinstance(page, dict)
        and type(page.get("schema")) is int
        and page["schema"] == 1
        and page.get("session") == session
        and _uint(page.get("start"))
        and _uint(page.get("stop"))
        and (page["start"], page["stop"]) == (start, stop),
        "wrong page",
    )
    rows = page.get("events")
    _require(
        isinstance(rows, list) and len(rows) == min(PAGE_SIZE, stop - start) > 0,
        "partial page",
    )
    for i, pair in enumerate(rows, start):
        _require(
            isinstance(pair, (list, tuple))
            and len(pair) == 2
            and _uint(pair[0])
            and pair[0] == i
            and isinstance(pair[1], dict)
            and isinstance(pair[1].get("kind"), str)
            and pair[1]["kind"]
            and pair[1].get("session", session) == session,
            "event identity",
        )
    return rows


def review(before, after, pages):
    """Verify the exact archived range including the preamble and idle tail."""
    digest = sha256()

    def include(packet):
        digest.update(
            json.dumps(
                packet, sort_keys=True, allow_nan=False, separators=(",", ":")
            ).encode()
            + b"\n"
        )

    counts = Counter()
    problems = Counter()
    first = None
    prev = None
    pre = 0
    alarm = None
    pages = iter(pages)
    include(before)
    include(after)
    for start, stop in ranges(before, after):
        page = next(pages, None)
        rows = validate_page(page, before["session"], start, stop)
        include(page)
        for index, event in rows:
            if index >= before["end"]:
                counts[event["kind"]] += 1
            if event["kind"] != "feedback":
                continue
            if index < before["end"]:
                pre += 1
            faults = []
            valid = all(
                _uint(event.get(k), 32) for k in ("epoch", "seq", "sample_us", "imu_us")
            )
            if not valid or not _uint(event.get("ns")):
                faults.append("invalid_clock")
                prev = None
            else:
                if event["epoch"] != before["epoch"]:
                    faults.append("epoch_changed")
                if (event["sample_us"] - event["imu_us"]) % 2**32 >= 75000:
                    faults.append("stale_imu")
                if prev is not None:
                    if (event["seq"] - prev["seq"]) % 2**32 != 1:
                        faults.append("sequence_gap")
                    if not 0 < (event["sample_us"] - prev["sample_us"]) % 2**32 < 75000:
                        faults.append("sample_gap")
                    if not 0 < event["ns"] - prev["ns"] < 75000000:
                        faults.append("host_gap")
                prev = event
            errors = event.get("servo_errors")
            if not (
                isinstance(errors, (list, tuple))
                and len(errors) == 15
                and all(_uint(code, 8) for code in errors)
            ):
                faults.append("unknown_servo_status")
            elif any(errors):
                faults.append("servo_alarm")
                if alarm is None:
                    alarm = {"index": index, "codes": list(errors)}
            if (
                event.get("watchdog") is not False
                or event.get("imu_ok") is not True
                or type(event.get("enabled")) is not bool
                or type(event.get("mask")) is not int
                or event["mask"] != 32767
            ):
                faults.append("bad_feedback")
            if faults and first is None:
                first = {"index": index, "faults": faults}
            problems.update(faults)
        if min(start + PAGE_SIZE, stop) == stop:
            c = before if stop == before["end"] else after
            if (
                prev is None
                or prev.get("enabled") is not False
                or (prev["epoch"], prev["seq"]) != (c["epoch"], c["seq"])
            ):
                problems["cursor_mismatch"] += 1
    sentinel = object()
    _require(next(pages, sentinel) is sentinel, "extra page")
    if not counts["feedback"]:
        problems["no_new_feedback"] += 1
    if counts["posture_start"] != after["starts"] - before["starts"]:
        problems["start_mismatch"] += 1
    if before["bad_frames"] != after["bad_frames"]:
        problems["decode_failures"] += after["bad_frames"] - before["bad_frames"]
    return {
        "archive_sha256": digest.hexdigest(),
        "preamble_feedback": pre,
        "counts": dict(counts),
        "anomalies": dict(problems),
        "first_feedback_issue": first,
        "first_servo_alarm": alarm,
        "source_authenticated": False,
        "real_acceptance": False,
        "hardware_clearance": False,
    }
