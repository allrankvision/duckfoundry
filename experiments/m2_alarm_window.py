"""Compare one saved DQO2 origin with the latest alarm snapshot, offline.

The two latches are independent. A common boot and a capture span shorter
than one counter wrap must be established externally. Even a full packet
with matching bits does not establish which physical request it answered.
"""

from m2_boot_survey import IDS
from m2_reply_provenance import decode as origin
from m2_status_survey import decode as survey


def reconcile(origin_packet, survey_packet, *, same_acquisition=False):
    """Keep both observations. Compare only the same sampled read window."""
    if type(same_acquisition) is not bool:
        raise ValueError("expected an explicit acquisition flag")
    if not isinstance(survey_packet, (bytes, bytearray)):
        raise TypeError("expected a status packet")
    o = origin(origin_packet)
    s = survey(survey_packet)
    if bool(s["alarms"]) != bool(s["alarm_mask"]) or (not s["alarms"] and s["last"]):
        raise ValueError("inconsistent alarm history")
    if s["alarms"] and (s["seq"] - s["last"]) % 2**32 >= 2**31:
        raise ValueError("ambiguous alarm age")
    stamp = o["window_seq"]
    if stamp is None:
        match = "empty_origin"
    elif not same_acquisition:
        match = "unverified_acquisition"
    elif (s["seq"] - stamp) % 2**32 >= 2**31:
        match = "survey_older_or_ambiguous"
    elif not s["alarms"]:
        match = "no_latched_alarm"
    elif s["last"] == stamp:
        match = "same_window"
    else:
        match = "different_windows"

    observed = {}
    for i, motor in enumerate(IDS):
        axis = None if o["axes"] is None else o["axes"][motor]
        latched = bool(s["alarm_mask"] & (1 << i))
        if not latched and not (
            axis
            and any(
                (axis[k] or 0) & 2
                for k in (
                    "header_or",
                    "status_or",
                    "short_header_or",
                    "other_length_header_or",
                )
            )
        ):
            continue
        present = (
            bool(s["alarm_valid"] & (1 << i))
            if "alarm_valid" in s
            else s["status"][i] != 255
        )
        status = s["status"][i] if latched and present else None
        header = s["header"][i] if latched else None
        if latched and not (header or status):
            raise ValueError("empty alarm under set mask")
        overlap = bool(header & status & 2) if status is not None else None
        # The common mask is OR(header & status) across full packets.
        # AND of the separate OR masks would synthesize split alarms.
        common = axis["common_bits_same_packet"] if axis else None
        same = bool(common & 2) if common is not None else None
        full = (
            bool((axis["header_or"] | axis["status_or"]) & 2)
            if common is not None
            else None
        )
        nonfull = (
            bool(
                ((axis["short_header_or"] or 0) | (axis["other_length_header_or"] or 0))
                & 2
            )
            if axis
            else None
        )
        conflict = None
        if match == "same_window":
            if not latched and (full or nonfull):
                conflict = "origin_bit_missing_from_axis_mask"
            elif overlap and same is False:
                conflict = "latched_overlap_without_paired_full_bit"
            elif same and not overlap:
                conflict = "paired_full_bit_not_in_latched_overlap"
        elif match == "no_latched_alarm" and (full or nonfull):
            conflict = "origin_bit_without_survey_alarm"
        observed[motor] = {
            "latched_header": header,
            "latched_status": status,
            "latched_field_overlap_bit1": overlap,
            "origin_full_bit1": full,
            "origin_nonfull_bit1": nonfull,
            "origin_common_bit1_in_full_packet": same,
            "origin_duplicate": axis["duplicate"] if axis else None,
            "origin_possible_read_echo": axis["possible_read_echo"] if axis else None,
            "comparison": conflict,
        }
    return {
        "alignment": match,
        "origin_window": stamp,
        "last_alarm_window": s["last"] if s["alarms"] else None,
        "observations": observed,
        "physical_request_verified": False,
        "root_cause": None,
        "hardware_clearance": False,
        "real_acceptance": False,
    }
