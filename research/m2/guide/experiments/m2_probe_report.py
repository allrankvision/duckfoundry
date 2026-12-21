"""Offline decoder for the disarm-only M2L1 image. No device discovery or writes."""

import argparse
import json
import time
from pathlib import Path

FIELDS = [
    "magic",
    "started_us",
    "elapsed_us",
    "ticks",
    "packets",
    "first_seq",
    "last_seq",
    "last_cmd",
    "faults",
    "rx_expired",
    "source_expired",
    "invalid_source",
    "late_tick",
    "bad_local",
    "bad_link",
    "outputs",
    "sequence_errors",
    "source_errors",
    "max_period_us",
    "max_sample_gap_us",
    "max_imu_age_us",
    "max_rx_us",
    "max_source_us",
    "max_transit_us",
    "max_queue_us",
    "max_work_us",
    "first_bits",
    "first_at_us",
    "first_tick",
    "prior_cmd",
    "prior_rx_age_us",
    "prior_source_age_us",
    "incoming_cmd",
    "incoming_source_age_us",
    "max_adopted_us",
    "max_arrival_gap_us",
    "notify_drops",
    "report_drops",
    "overruns",
    "invalid_commands",
]
REASONS = [
    "no_pulse",
    "receipt_expired",
    "source_expired",
    "incoming_stale",
    "tick",
    "local",
    "link",
    "output",
    "order",
    "source_order",
    "board",
]
TAG = 0x4D324C31
SIZE = len(FIELDS) + 9


def read_after_stop(read_word):
    """Use inside a read-only adapter. Reject a reboot or a changing snapshot."""

    def value(i):
        v = read_word(i)
        if type(v) is not int or not 0 <= v < 2**32:
            raise ValueError("invalid probe response")
        return v

    if value(0) != TAG:
        raise ValueError("probe absent or not sealed")
    words = [value(i) for i in range(SIZE)]
    if words != [value(i) for i in range(SIZE)]:
        raise ValueError("unstable probe snapshot")
    return words


CHANNELS = (
    "state",
    "edge_voltage",
    "boot_survey",
    "boot_error",
    "reply_origin",
    "boot_settings",
    "pair",
    "raw",
    "servo_reply",
    "cal_reply",
    "diagnostics",
    "voltage",
    "boot_pd",
)
DROP_REASONS = (
    "unknown",
    "write_lock",
    "link_lock",
    "capacity",
    "session",
    "short_write",
)
DROP_TAG = 0x4D324431
DROP_SIZE = 8 + len(CHANNELS) * len(DROP_REASONS)


def decode_drops(detail, words):
    """Correlate the reporter's half-open sequence window with the control clock."""
    c = decode(words)["counters"]
    if (
        type(detail) is not list
        or len(detail) != DROP_SIZE
        or any(type(v) is not int or not 0 <= v < 2**32 for v in detail)
        or detail[0] != DROP_TAG
    ):
        raise ValueError("invalid M2D1 detail")
    _, start, end, before, after, seq, channel, reason, *cells = detail
    total = sum(cells)
    if not (
        start == c["first_seq"] == 3000
        and end == c["last_seq"]
        and end > start
        and (after - before) % 2**32 == total == c["notify_drops"]
        and total <= (end - start) * len(CHANNELS)
    ):
        raise ValueError("unmatched report vs control interval")
    # Notification refusal has its own counter. Only the other three
    # cumulative counter deltas set the MCU's Board bit. Do not require
    # a second, unrelated board fault to read a notification failure.
    if (
        any(c[k] for k in ("report_drops", "overruns", "invalid_commands"))
        and not c["faults"] & 1024
    ):
        raise ValueError("missing board fault")
    if total:
        if (
            not start <= seq < end
            or channel >= len(CHANNELS)
            or reason >= len(DROP_REASONS)
            or not cells[channel * len(DROP_REASONS) + reason]
        ):
            raise ValueError("unmatched first notification failure")
    elif seq or channel or reason:
        raise ValueError("orphan notification failure")
    failures = {}
    for i, name in enumerate(CHANNELS):
        counts = cells[i * len(DROP_REASONS) : (i + 1) * len(DROP_REASONS)]
        if sum(counts) > end - start:
            raise ValueError("impossible per-channel count")
        if any(counts):
            failures[name] = {
                k: v for k, v in zip(DROP_REASONS, counts, strict=True) if v
            }
    return {
        "first": {
            "seq": seq,
            "channel": CHANNELS[channel],
            "reason": DROP_REASONS[reason],
        }
        if total
        else None,
        "primary": sum(cells[: len(DROP_REASONS)]),
        "other": sum(cells[len(DROP_REASONS) :]),
        "failures": failures,
        "hardware_clearance": False,
    }


def read_snapshot(controller, *, drop_detail=False, retain_invalid_detail=False):
    """Read-only helper for a locally authorized bench adapter after unloading."""
    deadline = time.monotonic() + 6.0

    def check_off():
        with controller.lock:
            fb = controller.feedback
            if (
                controller.mode not in ("shadow", "off")
                or controller.arm_pending
                or not fb
                or fb.enabled
                or not 0 <= time.monotonic() - controller.rx_time < 0.075
            ):
                raise ValueError("need recent unpowered feedback")

    def read(i):
        check_off()
        left = deadline - time.monotonic()
        if left <= 0:
            raise TimeoutError("probe read deadline")
        return controller.bridge.call("duck_m2_read", i, timeout=min(0.15, left))

    words = read_after_stop(read)
    check_off()
    result = {"words": words, "report": decode(words)}
    if drop_detail:
        # Optional report-task evidence does not change any primary decision.
        deadline = time.monotonic() + 10.0
        index = range(SIZE, SIZE + DROP_SIZE)
        if read(SIZE) != DROP_TAG:
            raise ValueError("detail not sealed")
        detail = [read(i) for i in index]
        if detail != [read(i) for i in index] or read(0) != TAG:
            raise ValueError("unstable notification detail")
        check_off()
        try:
            drops = decode_drops(detail, words)
        except ValueError as error:
            if not retain_invalid_detail:
                raise
            # Keep only stable, double-read raw words. No derived detail or
            # clearance. Leave the independent primary report unchanged.
            result.update(
                drop_words=detail, detail_error=str(error), hardware_clearance=False
            )
        else:
            result.update(drop_words=detail, drops=drops)
    return result


def decode(words):
    if (
        not isinstance(words, list)
        or len(words) != SIZE
        or any(type(x) is not int or not 0 <= x < 2**32 for x in words)
    ):
        raise ValueError("invalid probe record")
    d = dict(zip(FIELDS, words[: len(FIELDS)], strict=True))
    bins = words[len(FIELDS) :]
    if (
        d["magic"] != TAG
        or d["faults"] >> len(REASONS)
        or d["first_bits"] & ~d["faults"]
    ):
        raise ValueError("wrong format or unknown faults")
    if bool(d["faults"]) != bool(d["first_bits"]):
        raise ValueError("inconsistent first fault")
    flags = [s for i, s in enumerate(REASONS) if d["faults"] & (1 << i)]
    if not (
        1800000000 <= d["elapsed_us"] <= 1800020000
        and (d["last_seq"] - d["first_seq"]) % 2**32 + 1 == d["ticks"]
        and d["ticks"] >= 179000
        and d["ticks"] <= 181000
        and 89000 <= d["packets"] <= 91000
        and d["ticks"] - 10 <= sum(bins) < d["ticks"]
        and bins[-1] == d["source_expired"]
    ):
        flags.append("coverage")
    if d["packets"] > d["ticks"] or any(d[k] > d["ticks"] for k in FIELDS[9:18]):
        flags.append("counter_range")
    if not d["faults"] and any(d[k] for k in FIELDS[26:34]):
        flags.append("orphan_incident")
    if d["faults"] and (
        (d["first_tick"] - d["first_seq"]) % 2**32 >= d["ticks"]
        or (d["first_at_us"] - d["started_us"]) % 2**32 > d["elapsed_us"]
    ):
        flags.append("incident_range")
    if sum(bins) and min(8, d["max_source_us"] // 10000) != max(
        i for i, v in enumerate(bins) if v
    ):
        flags.append("histogram")
    if any(d[k] for k in FIELDS[9:18] + FIELDS[36:40]):
        flags.append("counter_review")
    if any(
        not 0 < d[k] <= 20000
        for k in ("max_period_us", "max_sample_gap_us", "max_imu_age_us", "max_work_us")
    ):
        flags.append("local_timing")
    if any(
        not 0 < d[k] < 75000
        for k in ("max_rx_us", "max_source_us", "max_adopted_us", "max_arrival_gap_us")
    ):
        flags.append("deadline")
    if max(d["max_transit_us"], d["max_queue_us"]) > d["max_adopted_us"]:
        flags.append("time_order")
    return {
        "counters": d,
        "prior_source_histogram": bins,
        "blockers": flags,
        "shadow_candidate": not flags,
        "hardware_clearance": False,
    }


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("words", type=Path)
    report = decode(json.loads(ap.parse_args().words.read_bytes()))
    print(json.dumps(report, indent=2))
    raise SystemExit(0 if report["shadow_candidate"] else 1)
