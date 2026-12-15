"""Offline comparison of two complete health archives.

Only an external witness can confirm interruption of the *servo* supply.
Bind that observation to the ordered archives with before_sha256 and
after_sha256 from survey_digest(). Supply independently verified controller
image digests in before_firmware_sha256 and after_firmware_sha256. These
digests are deployment evidence, not values inferred from a model name.
No identity, timestamp, raw session ID or digest is returned.

A complete comparison describes separately sampled bytes. It cannot
establish atomic words, effective current, a cause or permission to move.
The broadcast temporary gain cache may contain late replies. Agreement
with DQJ1 is only a consistency check, never evidence of power sequencing.
"""

import hashlib
import json
import re
from collections import Counter
from statistics import median

from m2_boot_settings import decode
from m2_boot_survey import IDS
from m2_boot_survey import decode as inventory
from m2_live_health import packet, review
from m2_reply_review import SLOTS
from m2_setup_window import match_setup


def survey_digest(data):
    """Canonical binding for local witness records. Does not authenticate the witness."""
    raw = json.dumps(data, sort_keys=True, allow_nan=False, separators=(",", ":"))
    return hashlib.sha256(raw.encode()).hexdigest()


def _histogram(pairs):
    return [
        {"low": a, "high": b, "axes": count}
        for (a, b), count in sorted(Counter(pairs).items())
    ]


def _check_boot_pd(raw, rows, issues):
    """Cross-check the earlier group read against individual DQJ1 bytes."""
    cache = raw.get("boot_pd")
    if not isinstance(cache, dict) or set(cache) != {str(axis) for axis in IDS}:
        issues.add("boot_pd_incomplete")
        return
    for axis, row in zip(IDS, rows, strict=True):
        gains = cache[str(axis)]
        if (
            not isinstance(gains, dict)
            or set(gains) != {"p", "d"}
            or any(type(v) is not int or not 0 <= v <= 255 for v in gains.values())
        ):
            issues.add("boot_pd_invalid")
        elif (gains["p"], gains["d"]) != (row[50], row[51]):
            issues.add("boot_pd_mismatch")


def _voltage_ok(cfg, decivolts):
    """Keep the status survey window and each axis's own configured limits."""
    return (
        75 <= decivolts <= 86
        and cfg["min_decivolts"] <= decivolts <= cfg["max_decivolts"]
    )


def _check_setup(snap, cfg, issues):
    raw = snap["raw"]
    # The host reports the median of the available voltage channels. Check
    # every channel of this packet, without equating different acquisition times.
    volts = raw.get("servo_voltage_v")
    summary = raw.get("voltage_v")
    age = raw.get("voltage_age_ms")
    if (
        not isinstance(volts, dict)
        or set(volts) != {str(axis) for axis in IDS}
        or any(
            type(v) not in (int, float) or not _voltage_ok(cfg[int(axis)], 10 * v)
            for axis, v in volts.items()
        )
        or type(summary) not in (int, float)
        or median(volts.values()) != summary
        or type(age) not in (int, float)
        or not 0 <= age <= 3000  # Host voltage cache timeout in milliseconds.
    ):
        issues.add("status_voltage_uncertain")
    rows = match_setup(raw, snap["setup"])["events"]
    previous_imu = None
    for row in rows:
        if any(type(code) is not int for code in row["servo_errors"]):
            issues.add("setup_servo_status_invalid")
        if any(
            type(row[k]) is not int or not 0 <= row[k] < 2**32
            for k in ("sample_us", "imu_us")
        ):
            issues.add("setup_imu_uncertain")
            continue
        # Adjacent encoder frames may share one IMU sample. A backward
        # clock or an extended IMU gap is inconsistent even before expiry.
        if (
            previous_imu is not None
            and (row["imu_us"] - previous_imu) % 2**32 >= 75_000
        ):
            issues.add("setup_imu_uncertain")
        previous_imu = row["imu_us"]
        age_us = (row["sample_us"] - row["imu_us"]) % 2**32
        if row is rows[-1]:
            # The MCU lag and elapsed time after host receipt form a lower
            # bound only. The actual transport delay was not measured.
            if type(raw["feedback_age_ms"]) not in (int, float):
                issues.add("setup_imu_uncertain")
                continue
            age_us += 1000 * raw["feedback_age_ms"]
        if age_us >= 75_000:
            issues.add("setup_imu_uncertain")


def _extract(data, issues):
    report = review(data)
    if report["blockers"]:
        issues.add("survey_blocked")
    if (
        data["result"] != report
        or "settings_error" in data
        or any(
            key.endswith("_error") and key != "boot_error"
            for key in data["reply_capture"]
        )
    ):
        issues.add("archive_inconsistent")
    if "settings_review" not in report or "reply_review" not in report or issues:
        issues.add("unverified_survey")
        return None
    start, end = data["start"], data["end"]
    session = start["setup"]["session"]
    if type(session) is not str or not session.strip():
        issues.add("session_unknown")
    cfg = inventory(bytes.fromhex(data["boot"]["packet"]))
    if any(not _voltage_ok(row, row["decivolts"]) for row in cfg.values()):
        issues.add("boot_voltage_uncertain")
    for snap in (start, end):
        _check_setup(snap, cfg, issues)
        raw = snap["raw"]
        runtime = raw["mcu_runtime"]
        if (
            type(runtime["servo_writes"]) is not int
            or runtime["servo_writes"] != 0
            or len(raw["cal_done"]) != len(IDS)
            or any(done is not False for done in raw["cal_done"])
        ):
            issues.add("write_history_uncertain")
        if (
            any(
                type(raw[k]) is not int or raw[k] != 0
                for k in (
                    "bad_frames",
                    "sequence_gaps",
                    "mcu_report_drops",
                    "mcu_overruns",
                    "mcu_invalid_commands",
                )
            )
            or raw["arm_failed"] is not False
            or any(
                type(runtime[k]) is not int or runtime[k] != 0
                for k in ("seat_failure", "reconnects")
            )
            or type(runtime["bridge_ready_us"]) is not int
            or runtime["bridge_ready_us"] <= 0
        ):
            issues.add("controller_history_uncertain")
    # A session change may only reflect a host restart. The boot-time bridge
    # marker is stable while the MCU runs. A collision remains inconclusive.
    boot_marker = start["raw"]["mcu_runtime"]["bridge_ready_us"]
    if boot_marker != end["raw"]["mcu_runtime"]["bridge_ready_us"]:
        issues.add("boot_changed")
    for field in ("first", "last"):
        paired = packet(data[field])
        probe = data[field]["ankle_diagnostic"]
        if (
            paired["version"] != 4
            or paired["incomplete"]
            or paired["delivery"]["skipped"]
            or paired["alarm_valid"]
            or paired["previous_valid"]
        ):
            issues.add("survey_history_uncertain")
        if not probe or any(type(v) is not int or v != 0 for v in probe.values()):
            issues.add("individual_probe_history")
        if any(
            not _voltage_ok(cfg[m], v)
            for m, v in zip(IDS, paired["voltage"], strict=True)
        ):
            issues.add("paired_voltage_uncertain")
    fixed_boot = tuple(
        tuple(v for k, v in cfg[m].items() if k not in ("temperature_c", "decivolts"))
        for m in IDS
    )
    packets = [bytes.fromhex(s) for s in data["settings_capture"]["packets"]]
    settings = [decode(p) for p in packets]
    if (
        report["settings_review"]["valid_windows"] != 20 * len(IDS)
        or settings[0]["elapsed_saturated"]
        or not settings[0]["elapsed_us"]
    ):
        issues.add("boot_capture_incomplete")
    # A circular refresh may straddle a period boundary. Offsets refer to
    # state reports, not wall time. Never count an older retransmission twice.
    ages = report["reply_review"]["age_ticks"]
    phases = [73, 17, 29, 87, *(104 + 20 * i for i in range(len(IDS)))]
    seq = [end["raw"]["mcu_seq"] - ages[k] for k in ("boot_error", *SLOTS)]
    seq.extend(x["report_seq"] for x in settings)
    offsets = {(s - phase) % 500 for s, phase in zip(seq, phases, strict=True)}
    if (
        min(seq) <= 0
        or len(set(seq)) != len(seq)
        or max(seq) - min(seq) >= 500
        or len(offsets) != 1
        or any(
            (report[k] - 53) % 100 != min(offsets) % 100
            for k in ("first_seq", "last_seq")
        )
    ):
        issues.add("diagnostic_refresh_inconsistent")
    rows = [{w["address"]: w["byte"] for w in x["windows"]} for x in settings]
    for snap in (start, end):
        _check_boot_pd(snap["raw"], rows, issues)
    fixed = tuple(
        tuple(row[a] for a in (16, 17, 28, 29, 33, 38, 21, 22, 46, 47, 48, 49, 50, 51))
        for row in rows
    )
    return {
        "session": session,
        "marker": boot_marker,
        "fixed": (fixed_boot, fixed),
        "snapshot": tuple(p[8:] for p in packets),
        "reports": tuple(packets),
        "target": tuple((row[44], row[45]) for row in rows),
        "protection": tuple((row[28], row[29]) for row in rows),
    }


def compare_settings(before, after, *, witness=None):
    """Compare observations. The only physical assertion is servo_power_interrupted=True."""
    problems = set()
    witness = witness if isinstance(witness, dict) else {}
    if witness.get("servo_power_interrupted") is not True:
        problems.add("servo_power_interruption_unconfirmed")
    hashes = [witness.get(f"{side}_firmware_sha256") for side in ("before", "after")]
    if not all(isinstance(h, str) and re.fullmatch("[a-f0-9]{64}", h) for h in hashes):
        problems.add("controller_firmware_unverified")
    elif hashes[0] != hashes[1]:
        problems.add("controller_firmware_changed")
    captures = []
    counts = {}
    for side, data in (("before", before), ("after", after)):
        issues = set()
        capture = None
        try:
            if witness.get(f"{side}_sha256") != survey_digest(data):
                problems.add(f"{side}_witness_unbound")
            capture = _extract(data, issues)
        except (
            KeyError,
            IndexError,
            TypeError,
            ValueError,
            AttributeError,
            OverflowError,
        ):
            issues.add("invalid_archive")
        problems.update(f"{side}_{k}" for k in issues)
        counts[side] = _histogram(capture["target"]) if capture and not issues else None
        captures.append(capture)
    left, right = captures
    comparison = None
    if left and right:
        if left["session"] == right["session"]:
            problems.add("same_session")
        if left["marker"] == right["marker"]:
            problems.add("controller_restart_unverified")
        if left["snapshot"] == right["snapshot"]:
            problems.add("same_or_indistinguishable_boot_cache")
        if set(left["reports"]) & set(right["reports"]):
            problems.add("repeated_settings_report")
        if left["fixed"] != right["fixed"]:
            problems.add("fixed_settings_or_servo_firmware_changed")
        if len(set(left["target"])) < 2:
            problems.add("baseline_not_split")
        if not problems:
            if (
                len(set(right["target"])) == 1
                and right["target"] == right["protection"]
            ):
                comparison = "uniform_matches_protection_bytes"
            elif right["target"] == left["target"]:
                comparison = "same_split"
            elif len(set(right["target"])) == 1:
                comparison = "uniform_differs_from_protection_bytes"
            else:
                comparison = "changed_split"
    return {
        "blockers": sorted(problems),
        "observed_target_byte_pairs": counts,
        "witnessed_comparison": comparison,
        "atomic_words": False,
        "effective_current": None,
        "root_cause": None,
        "hardware_clearance": False,
    }
