"""Read-only v2/v3/v4 survey cross-check. Never grants clearance or commands motion."""
import json
import time
from urllib.request import ProxyHandler, build_opener

from m2_boot_survey import IDS, decode as boot_decode
from m2_status_survey import decode
from m2_setup_window import match_setup


def packet(item):
    if item["off_snapshot"] is not True:
        raise ValueError("Expected unloaded survey")
    pair = decode(bytes.fromhex(item["packet"]))
    if pair.get("version") not in (2, 3, 4):
        raise ValueError("Missing v2/v3/v4 survey")
    return pair


def _boot_pending(boot):
    # The host cache is explicitly null until a boot broadcast arrives.
    return (isinstance(boot, dict) and boot.get("boot_only") is True
            and "packet" in boot and boot["packet"] in (None, ""))


def _empty_settings(view):
    """Only this explicit empty cache can be retried. Preserve every reply."""
    return (isinstance(view, dict)
            and set(view) == {"boot_only", "hardware_clearance", "simultaneous",
                              "complete_transport", "packets"}
            and view["boot_only"] is True and view["hardware_clearance"] is False
            and view["simultaneous"] is False and view["complete_transport"] is False
            and view["packets"] == [None] * 15)


def probe_blockers(first, last):
    """An optional isolated joint trace survives a later clean feedback window."""
    field = "ankle_diagnostic"
    if field not in first and field not in last:
        return []
    a, b = first.get(field), last.get(field)
    if not isinstance(a, dict) or not isinstance(b, dict) or a != b:
        return ["probe_changed_or_missing"]
    keys = ("session", "id", "phase", "on", "off", "fault", "reason", "samples", "elapsed_us")
    if any(type(a.get(k)) is not int or a[k] < 0 for k in keys):
        return ["probe_invalid"]
    if a["fault"] or a["reason"]:
        return ["probe_fault"]
    if not a["session"]:
        return ["probe_invalid"] if any(a.values()) else []
    if (a["id"] not in (14, 24) or a["on"] != 1 or a["off"] != 1
            or a["phase"] not in (5, 6) or not 0 < a["elapsed_us"] <= 180000 or not a["samples"]):
        return ["probe_unconfirmed"]
    if a["phase"] == 6 and (a.get("target_ticks") != 8 or a.get("end_target_ticks") != 0):
        return ["probe_incomplete_return"]
    return []


def review(evidence):
    """Require a new broadcast inside the closing, synchronized off window."""
    a, b = evidence["start"], evidence["end"]
    first, last = (packet(evidence[k]) for k in ("first", "last"))
    boot = evidence["boot"]
    if boot["boot_only"] is not True:
        raise ValueError("Missing boot inventory")
    issues = probe_blockers(evidence["first"], evidence["last"])
    if _boot_pending(boot):
        inventory = None
        issues.extend(("boot_not_ready", "survey_unavailable"))
    else:
        inventory = boot_decode(bytes.fromhex(boot["packet"]))
    if first["version"] != last["version"]:
        issues.append("survey_version_changed")
    elif last["version"] >= 3:
        for name in ("skipped","offline","rejected"):
            if first["delivery"][name] != last["delivery"][name]:
                issues.append("state_" + name)
    for snap in (a, b):
        raw = snap["raw"]
        rows = match_setup(raw, snap["setup"])["events"]
        if (raw.get("mcu_servo_debug") is not False or raw.get("mcu_calibrating") is not False):
            issues.append("exclusive_mode_or_unknown")
        if (raw["enabled"] is not False or raw["arming"] is not False
                or raw["mode"] not in ("off","shadow") or raw["servo_alarms"] != {}
                or raw["mcu_watchdog"] is not False or raw["imu_ok"] is not True
                or not 0 <= raw["feedback_age_ms"] < 75 or raw["raw_mask"] != 32767
                or any(r["servo_errors"] != [0]*15 or r["watchdog"] is not False
                       or r["imu_ok"] is not True for r in rows)):
            issues.append("invalid_feedback")
    start, end = a["raw"], b["raw"]
    if (not a["setup"]["session"] or a["setup"]["session"] != b["setup"]["session"]
            or a["setup"]["events"][-1]["epoch"] != rows[-1]["epoch"]):
        issues.append("session_changed")
    if (not 0 < evidence["elapsed_s"] <= 3 or not
            0 < last["seq"] - start["mcu_seq"] <= end["mcu_seq"] - start["mcu_seq"] <= 320
            or last["seq"] not in {r["seq"] for r in rows}
            or not 0 < last["seq"] - first["seq"] <= 220):
        issues.append("stale_snapshot")
    for k in ("sequence_gaps","bad_frames","mcu_report_drops","mcu_overruns"):
        if start[k] != end[k]:
            issues.append(k)
    for key in ("complete","incomplete","alarms","mismatch"):
        if last[key] < first[key]:
            issues.append("counter_reset")
    if last["incomplete"] != first["incomplete"]:
        issues.append("incomplete_reads")
    for s in (first, last):
        if s["seq"] != s["complete"] + s["incomplete"] or s["valid"] != 32767:
            issues.append("invalid_survey")
        if s["alarms"] or s["alarm_mask"] or s["last"] or any(s["header"]) or any(s["status"]):
            issues.append("latched_alarm")
        if s["mismatch"]:
            issues.append("field_mismatch")
    for i, motor in enumerate(IDS):
        if any(not 75 <= s["voltage"][i] <= 86 for s in (first,last)):
            issues.append(f"voltage_{motor}")
        if inventory is None:
            continue
        m = inventory[motor]
        if None in m.values() or m["torque"] != 0 or m["status"] != 0:
            issues.append(f"boot_{motor}")
        if m["temperature_limit_c"] is None or any(
                s["temp"][i] >= m["temperature_limit_c"] for s in (first,last)):
            issues.append(f"temperature_{motor}")
    extra = {}
    if "settings_capture" in evidence:
        from m2_settings_review import review_settings
        report = review_settings(evidence["settings_capture"], end["mcu_seq"])
        extra["settings_review"] = report
        issues.extend(report["blockers"])
    if "settings_initial" in evidence:
        if "settings_capture" not in evidence or not _empty_settings(evidence["settings_initial"]):
            issues.append("settings_invalid_retry")
    if "reply_capture" in evidence:
        from m2_reply_review import review_replies
        cache = evidence["reply_capture"]
        report = review_replies(cache.get("boot_error"), cache.get("reply_origin"), end["mcu_seq"])
        extra["reply_review"] = report
        issues.extend(report["blockers"])
    return dict(blockers=sorted(set(issues)), first_seq=first["seq"], last_seq=last["seq"],
                complete_delta=last["complete"]-first["complete"], alarms=last["alarms"],
                gap_delta=end["sequence_gaps"]-start["sequence_gaps"],
                missed_delta=end["loop_missed"]-start["loop_missed"],
                min_decivolts=min(first["voltage"] + last["voltage"]),
                max_celsius=max(first["temp"] + last["temp"]), **extra)


def collect(url, path, *, reply_evidence=False, settings_evidence=False):
    client = build_opener(ProxyHandler({}))
    base = url.rstrip("/") + "/api/"
    start = time.monotonic()
    data = {}

    def get(endpoint):
        with client.open(base + endpoint, timeout=2) as response:
            return json.load(response)

    try:
        # Preserve the MCU latch even if recent alarms prevent a clean window.
        data["first"] = get("servo/status-pair")
        data["start"] = get("posture/v1/setup-window")
        data["boot"] = get("servo/boot-survey")
        if reply_evidence:
            cache = data["reply_capture"] = {}
            for field, endpoint in (("boot_error", "boot-error"), ("reply_origin", "reply-origin")):
                try:
                    cache[field] = get("servo/" + endpoint)
                except (ValueError, OSError) as exc:
                    cache[field + "_error"] = type(exc).__name__
        if settings_evidence:
            data["settings_capture"] = None
            try:
                data["settings_capture"] = get("servo/boot-settings")
                if _empty_settings(data["settings_capture"]):
                    # One more cached GET in the same setup interval. A
                    # concurrent fragment update can mask a complete set.
                    data["settings_initial"] = data["settings_capture"]
                    data["settings_capture"] = get("servo/boot-settings")
            except (ValueError, OSError) as exc:
                data["settings_error"] = type(exc).__name__
        seq = packet(data["first"])["seq"]
        while True:
            time.sleep(.18)
            data["last"] = get("servo/status-pair")
            latest = packet(data["last"])["seq"]
            if (latest > max(seq, data["start"]["raw"]["mcu_seq"])
                    or time.monotonic()-start > 2.3):
                break
        data["end"] = get("posture/v1/setup-window")
        data["elapsed_s"] = time.monotonic()-start
        data["result"] = review(data)
    except (KeyError, TypeError, ValueError, OSError, IndexError) as exc:
        issues = ["survey_unavailable"]
        if _boot_pending(data.get("boot")):
            issues.append("boot_not_ready")
        for k in ("first", "last"):
            try:
                s = packet(data[k])
                if s["alarms"] or s["alarm_mask"]:
                    issues.append("latched_alarm")
            except (KeyError, TypeError, ValueError):
                continue
        data["result"] = dict(blockers=sorted(set(issues)), error=type(exc).__name__)
    with path.open("x") as out:
        json.dump(data, out, allow_nan=False)
    return data["result"]


def voltage_series(records):
    """Deduplicate overlapping broadcasts, keeping the initial readings as well."""
    samples = {}
    session = None
    previous = None
    for data in records:
        issues = review(data)["blockers"]
        if any(not k.startswith("voltage_") for k in issues):
            raise ValueError("Not a continuous voltage-only comparison")
        key = (data["start"]["setup"]["session"], data["start"]["setup"]["events"][-1]["epoch"])
        if session is not None and session != key:
            raise ValueError("Mixed sessions")
        session = key
        first, last = packet(data["first"]), packet(data["last"])
        if previous is not None and first != previous:
            raise ValueError("Missing or conflicting overlapping broadcast")
        for s in (first,last):
            samples[s["seq"]] = s["voltage"]
        previous = last
    if not samples:
        raise ValueError("No surveys")
    return dict(motor_ids=list(IDS), unit="0.1 V", seq_offset=[k-min(samples) for k in samples],
                decivolts=list(samples.values()))


if __name__ == "__main__":
    import argparse
    from pathlib import Path
    cli = argparse.ArgumentParser(description="Export voltage-only results from adjacent local captures")
    cli.add_argument("inputs", nargs="+", type=Path)
    cli.add_argument("--output", type=Path, required=True)
    args = cli.parse_args()
    result = voltage_series(json.loads(f.read_text()) for f in args.inputs)
    with args.output.open("x") as out:
        json.dump(result, out, separators=(",", ":"))
        out.write("\n")
