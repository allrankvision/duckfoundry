"""Corroborate dated boot replies. No inference about loaded current or clearance."""

from m2_boot_settings import SIZE, _settings_complete, decode
from m2_boot_survey import IDS


def review_settings(envelope, last_seq):
    if type(last_seq) is not int or not 0 <= last_seq < 2**32:
        raise ValueError("Invalid reference sequence")
    issues = set()
    ages = {}
    findings = {}
    values = {}
    valid = 0
    if (
        not isinstance(envelope, dict)
        or envelope.get("boot_only") is not True
        or envelope.get("hardware_clearance") is not False
        or envelope.get("simultaneous") is not False
        or type(envelope.get("complete_transport")) is not bool
        or not isinstance(envelope.get("packets"), list)
        or len(envelope["packets"]) != 15
    ):
        issues.add("settings_envelope")
        envelope = {"packets": [None] * 15, "complete_transport": False}
    parts = [None] * 15
    for i, raw in enumerate(envelope["packets"]):
        axis = str(IDS[i])
        if raw is None:
            issues.add("settings_pending")
            continue
        try:
            if not isinstance(raw, str) or len(raw) != 2 * SIZE:
                raise ValueError
            p = bytes.fromhex(raw)
            row = decode(p)
            if p[15] != i:
                raise ValueError
        except ValueError:
            issues.add("settings_invalid")
            continue
        parts[i] = p
        age = (last_seq - row["report_seq"]) & 0xFFFFFFFF
        if age > 800:
            issues.add("settings_stale")
        if age in ages.values():
            issues.add("settings_duplicate_seq")
        ages[axis] = age
        if not row["both_torque_reads_zero"]:
            issues.add("settings_off_unconfirmed")
        for w in row["windows"]:
            reasons = []
            if w["attempted"] and (
                w["overflow_header_or"] or any(r["header"] for r in w["replies"])
            ):
                reasons.append("error_header")
                issues.add("settings_error_header")
            if w["possible_echo"]:
                # A distinct echoed request is not an error reply.
                reasons.append("possible_echo")
            if w["byte"] is None:
                reasons.append("unknown")
                issues.add("settings_unknown")
            else:
                valid += 1
                values.setdefault(str(w["address"]), {}).setdefault(
                    str(w["byte"]), []
                ).append(IDS[i])
            if reasons:
                findings.setdefault(axis, []).append([w["address"], reasons])
    if not _settings_complete(parts) or envelope["complete_transport"] is not True:
        issues.add("settings_incomplete")
    # Show splits, never score a volatile current or a different mode as a fault.
    return {
        "blockers": sorted(issues),
        "age_ticks": ages,
        "valid_windows": valid,
        "findings": findings,
        "observed_splits": {
            reg: groups
            for reg, groups in values.items()
            if len(groups) > 1 and reg not in ("69", "70")
        },
        "boot_only": True,
        "simultaneous": False,
        "hardware_clearance": False,
    }
