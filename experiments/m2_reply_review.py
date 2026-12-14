"""Additive review of cached DQE1 and DQO2 observations. No control interface.

The four reports describe different times. Counters may overlap. In particular
a non-full BIT1 may be a request echo. No report identifies a failed motor.
"""

import itertools

from m2_boot_error import REGS
from m2_boot_error import decode as boot_decode
from m2_reply_provenance import decode

SLOTS = ("first_anomaly", "first_full_bit1", "first_nonfull_bit1")
COUNTS = ("anomaly_windows", "full_bit1_windows", "nonfull_bit1_windows")


def review_replies(boot, reply, last_seq):
    """Keep an observed alarm even when a *different* slot is unavailable."""
    if type(last_seq) is not int or not 0 <= last_seq < 2**32:
        raise ValueError("Invalid reference sequence")
    issues = set()
    reports = {}
    counters = []
    boot_axes = {}

    def read(key, value, decoder):
        if not value:
            issues.add(key + "_pending")
            return None
        try:
            d = decoder(bytes.fromhex(value))
            if d.get("slot", key) != key:
                raise ValueError("Wrong slot")
        except (ValueError, TypeError):
            issues.add(key + "_invalid")
            return None
        # Cache TTL is 8 s. Keep the evidence even if it is out of date.
        age = (last_seq - d["report_seq"]) & 0xFFFFFFFF
        if age > 800:
            issues.add(key + "_stale")
        reports[key] = age
        return d

    if not isinstance(boot, dict) or boot.get("boot_only") is not True:
        issues.add("boot_error_envelope")
        boot = {}
    b = read("boot_error", boot.get("packet"), boot_decode)
    if b:
        for motor, a in b["axes"].items():
            findings = []
            if a["returned"] != list(REGS):
                findings.append("incomplete")
            if a["error_or"] or a["status_data_or"]:
                findings.append("error_or_status")
            if a["short_windows"]:
                findings.append("short")
            if a["duplicate"]:
                findings.append("duplicate")
            if findings:
                boot_axes[str(motor)] = findings
                issues.add("boot_reply_review")
    if not isinstance(reply, dict):
        reply = {}
    if (
        reply.get("historical_only") is not True
        or reply.get("simultaneous") is not False
        or reply.get("hardware_clearance") is not False
    ):
        issues.add("reply_origin_envelope")
    for slot in SLOTS:
        d = read(slot, reply.get(slot), decode)
        if d:
            counts = tuple(d[k] for k in COUNTS)
            counters.append((reports[slot], counts))
            issues.update(key for key, n in zip(COUNTS, counts, strict=True) if n)
    counters.sort(reverse=True)
    for (a, past), (b, recent) in itertools.pairwise(counters):
        if a == b or any(
            not 0 <= y - x <= a - b for x, y in zip(past, recent, strict=True)
        ):
            issues.add("reply_counter_discontinuity")
    return {
        "blockers": sorted(issues),
        "age_ticks": reports,
        "boot_findings": boot_axes,
        "simultaneous": False,
        "hardware_clearance": False,
    }
