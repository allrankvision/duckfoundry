"""Offline DQJ1 audit of configuration retained by a position-only write.

Scope is one archived controller profile. No write recommendation, no evidence
about DQB1-only fields, current under load or changes since boot.
"""

from m2_boot_settings import REGS, decode
from m2_settings_review import review_settings

# Byte observations after the witnessed supply interruption. Addresses 69 and
# 70 are volatile readings. Require valid replies but never compare their values.
REFERENCE = dict(
    zip(
        REGS,
        (0, 232, 3, 52, 1, 4, 200, 5, 10, 52, 1, 0, 0, 232, 3, 5, 10, None, None, 0),
        strict=True,
    )
)


def compare_boot_bytes(envelope, last_seq):
    """Report every difference, including identical changes on every axis."""
    review = review_settings(envelope, last_seq)
    if review["blockers"] or review["findings"] or review["valid_windows"] != 300:
        raise ValueError("Incomplete or ambiguous DQJ1 observations")
    differences = []
    for packet in envelope["packets"]:
        axis = decode(bytes.fromhex(packet))
        for row in axis["windows"]:
            addr = row["address"]
            expected = REFERENCE[addr]
            if expected is not None and row["byte"] != expected:
                differences.append(
                    {
                        "axis": axis["axis"],
                        "address": addr,
                        "observed": row["byte"],
                        "reference": expected,
                    }
                )
    return {
        "scope": "archived_DQJ1_only",
        "matches_reference": not differences,
        "differences": differences,
        "atomic_words": False,
        "current_state_known": False,
        "alarm_root_cause": None,
        "hardware_clearance": False,
        "real_acceptance": False,
    }
