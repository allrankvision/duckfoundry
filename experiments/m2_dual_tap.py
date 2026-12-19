"""Compare two passive UART observations with a single DQO2 latch.

Accept a wire-window/v1 dictionary with controller-side "external" and
branch-side "remote" observations. See test_m2_dual_tap.example for the
additional boot, gate, location and timing fields. Both streams use MCU
direction conventions and the same unwrapped microsecond clock.

This narrow comparison requires an isolated full 0x02/0x02 alarm in
slot 2, 15 single full replies at each tap, and unique byte alignment.
Any ambiguity leaves the result unknown. Retain the underlying records
locally, including rejected inputs. The comparison cannot authenticate
evidence references, identify an emitter or establish request ownership.
"""

from m2_boot_survey import IDS
from m2_reply_provenance import decode
from m2_wire_review import SCHEMA, review

# One canonical broadcast read of ten registers followed by the full replies.
REQUEST_SIZE = 8 + len(IDS)
REPLY_SIZE = 16
BYTE_US = 10  # Nominal 1 Mbaud, 8N1. The timing bounds must cover any drift.


class _Unknown(ValueError):
    """Only fixed reason strings may be returned in a public report."""


def _require(condition, reason):
    if not condition:
        raise _Unknown(reason)


def _unsigned(value):
    _require(type(value) is int and value >= 0, "invalid_integer")
    return value


def _reference(value):
    _require(isinstance(value, str) and value.strip(), "missing_reference")


def _target(mcu):
    """Identify the one admissible alarm using same-packet bits."""
    _require(mcu["continuous_epoch"] is True, "unverified_epoch")
    for key in ("boot_evidence", "binding_evidence", "gate_evidence"):
        _reference(mcu[key])
    # The single-tap review already validated the packet against its envelope.
    info = decode(bytes.fromhex(mcu["packet"]))
    _require(info["slot"] == "first_full_bit1", "wrong_origin")
    _require(
        info["full_bit1_windows"] == 1 and info["nonfull_bit1_windows"] == 0,
        "repeated_or_nonfull_bit1",
    )
    affected = []
    for i, axis in enumerate(IDS):
        row = info["axes"][axis]
        _require(
            row["full_seen"]
            and not row["bad_checksum_seen"]
            and not row["invalid_position_seen"]
            and not row["fields_differed"]
            and not row["duplicate"]
            and row["short_header_or"] is None
            and row["other_length_header_or"] is None,
            "uncertain_mcu_reply",
        )
        _require(row["header_or"] in (0, 2), "other_alarm")
        if row["common_bits_same_packet"] == 2:
            affected.append(i)
    _require(len(affected) == 1, "ambiguous_axis")
    return affected[0]


def _review(mcu, tap):
    # Reuse the public one-tap interface for direction, timing, coverage,
    # request, parser and DQO2 envelope checks at both observation points.
    result = review({"schema": SCHEMA, "mcu": mcu, "external": tap})
    _require(result["comparison"] in ("agree", "different"), "incomplete_wire_review")
    _require(
        result["wire_first_full_in_request_order"] is True
        and result["possible_broadcast_echoes"] == 0
        and len(result["axes"]) == len(IDS),
        "ambiguous_window_shape",
    )
    return result


def _tap(mcu, tap, endpoint, target, report):
    _require(tap["endpoint"] == endpoint, "wrong_endpoint")
    for field in ("channel", "location_evidence"):
        _reference(tap[field])
    for field in ("boot_evidence", "gate_evidence", "binding_evidence"):
        _require(tap[field] == mcu[field], "different_gate_or_boot")
    _require(_unsigned(tap["target_index"]) == target, "wrong_endpoint_axis")
    _require(_unsigned(tap["report_seq"]) == mcu["report_seq"], "wrong_report")

    paired = False
    for i, axis in enumerate(report["axes"]):
        packets = axis["packets"]
        _require(
            axis["axis_index"] == i
            and len(packets) == 1
            and packets[0]["kind"] == "full"
            and packets[0]["checksum_ok"] is True
            and packets[0]["invalid_position"] is False,
            "uncertain_wire_reply",
        )
        pair = packets[0]["header"], packets[0]["status65"]
        _require(
            pair == (0, 0) or (i == target and pair == (2, 2)),
            "unexpected_alarm_pattern",
        )
        if i == target:
            paired = pair == (2, 2)

    # review() has excluded ambiguous gate edges. Require canonical lengths
    # before indexing into the raw replies. Extra sync prefixes are ambiguous.
    edges = [
        row
        for row in tap["bytes"]
        if mcu["open_us"] <= row["start_us"] and row["stop_us"] <= mcu["close_us"]
    ]
    _require(
        len(edges) == REQUEST_SIZE + REPLY_SIZE * len(IDS),
        "noncanonical_stream_length",
    )
    for row in edges:
        duration = row["stop_us"] - row["start_us"]
        _require(
            abs(duration - BYTE_US) <= 2 * tap["relative_error_bound_us"],
            "byte_duration",
        )
    return edges, paired


def _align(record, left, right):
    """Require a unique counterpart for every start and stop edge."""
    a, b = record["external"], record["remote"]
    _require(a["channel"].strip() != b["channel"].strip(), "same_channel")
    _require(
        a["location_evidence"].strip() != b["location_evidence"].strip(),
        "same_location_reference",
    )
    _reference(record["skew_evidence"])
    error = a["relative_error_bound_us"] + b["relative_error_bound_us"]
    margin = _unsigned(record["propagation_bound_us"]) + error
    for i, row in enumerate(left):
        _require(row["direction"] == right[i]["direction"], "direction_mismatch")
        for edge in ("start_us", "stop_us"):
            t = row[edge]
            _require(abs(t - right[i][edge]) <= margin, "tap_skew")
            if row["direction"] == "tx":
                # The known controller-originated request cannot arrive at
                # the branch earlier than the joint measurement error permits.
                _require(t - right[i][edge] <= error, "request_order")
            # Each stream is strictly time-ordered, so immediate neighbors
            # suffice to reject any non-unique pairing in either direction.
            for j in (i - 1, i + 1):
                if 0 <= j < len(right):
                    _require(abs(t - right[j][edge]) > margin, "ambiguous_byte_pair")


def compare(record):
    """Report only aggregate differences. Never echo input bytes or metadata.

    near_pair and far_pair refer to the controller and branch observations
    of the affected logical axis. A false value means a complete 0/0 reply.
    A null value means the strict comparison was inconclusive.
    """
    out = {
        "scope": "single_full_paired_bit1",
        "comparison": "unknown",
        "reason": None,
        "controller_vs_latch": "unknown",
        "near_pair": None,
        "far_pair": None,
        "different_reply_bytes": None,
        "different_reply_bits": None,
        "different_target_reply_bits": None,
        "physical_emitter_verified": False,
        "request_ownership": None,
        "external_provenance_verified": False,
        "power_integrity": None,
        "hardware_clearance": False,
        "real_acceptance": False,
        "root_cause": None,
    }
    try:
        _require(record["schema"] == SCHEMA, "wrong_schema")
        mcu = record["mcu"]
        near, far = record["external"], record["remote"]
        report = _review(mcu, near)
        target = _target(mcu)
        left, controller = _tap(mcu, near, "controller", target, report)
        right, branch = _tap(mcu, far, "actuator_branch", target, _review(mcu, far))
        _align(record, left, right)
        delta = [
            x["value"] ^ y["value"]
            for x, y in zip(left[REQUEST_SIZE:], right[REQUEST_SIZE:], strict=True)
        ]
        offset = REPLY_SIZE * target
        target_delta = delta[offset : offset + REPLY_SIZE]
        if any(delta):
            comparison = "wire_observations_differ"
        elif report["comparison"] == "different":
            comparison = "wire_agrees_latch_differs"
        else:
            comparison = "all_observed_fields_agree"
        out.update(
            comparison=comparison,
            controller_vs_latch=report["comparison"],
            far_pair=branch,
            near_pair=controller,
            different_reply_bytes=sum(bool(v) for v in delta),
            different_reply_bits=sum(v.bit_count() for v in delta),
            different_target_reply_bits=sum(v.bit_count() for v in target_delta),
        )
    except _Unknown as exc:
        out["reason"] = str(exc)
    except (KeyError, TypeError, ValueError, AttributeError, IndexError, OverflowError):
        out["reason"] = "invalid_or_incomplete_record"
    return out
