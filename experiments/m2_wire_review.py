"""Passive, offline SCS byte capture versus one archived DQO2 latch.

The observer must supply a complete, direction-resolved transaction and
independent evidence for the MCU collection boundaries and clock bound.
All edge times are unwrapped microseconds on one MCU epoch. The bound
covers relative clock mapping, sampling and gate timing error for the
entire capture. Neither host arrival time nor a nominal UART timeout is
a collection boundary. See test_m2_wire_review.example for the input.

Only compare fields represented in the latch. A matching checksum does
not authenticate a packet or identify the request that produced it.
"""

from m2_boot_survey import IDS
from m2_reply_provenance import SIZE, decode

SCHEMA = "duckfoundry.wire-window/v1"


class _Gap(ValueError):
    """A stable, non-identifying reason for leaving the comparison unknown."""


def _check(condition, reason):
    if not condition:
        raise _Gap(reason)


def _natural(n):
    _check(type(n) is int and n >= 0, "invalid_integer")
    return n


def _proof(value):
    _check(isinstance(value, str) and value.strip(), "missing_evidence_reference")


def _latch(mcu):
    _proof(mcu["capture"])
    _proof(mcu["gate_evidence"])
    _natural(mcu["epoch"])
    _check(mcu["gate"] == "measured_state_collection", "unverified_gate")
    _check(_natural(mcu["open_us"]) < _natural(mcu["close_us"]), "invalid_gate")
    _check(
        isinstance(mcu["packet"], str) and len(mcu["packet"]) == 2 * SIZE,
        "invalid_latch",
    )
    try:
        item = decode(bytes.fromhex(mcu["packet"]))
    except (ValueError, TypeError) as exc:
        raise _Gap("invalid_latch") from exc
    _check(item["window_seq"] is not None, "empty_latch")
    _check(
        item["slot"] == mcu["slot"]
        and item["window_seq"] == _natural(mcu["window_seq"])
        and item["report_seq"] == _natural(mcu["report_seq"]),
        "wrong_latch",
    )
    return item["axes"]


def _window(mcu, external):
    _check(
        external["kind"] == "independent_uart"
        and external["clock"] == "unwrapped_mcu_us",
        "unverified_observer",
    )
    _proof(external["sync_evidence"])
    _proof(external["direction_evidence"])
    _check(
        external["capture"] == mcu["capture"]
        and _natural(external["epoch"]) == mcu["epoch"]
        and _natural(external["window_seq"]) == mcu["window_seq"],
        "capture_mismatch",
    )
    _check(
        external["complete"] is True
        and _natural(external["dropped_bytes"]) == 0
        and _natural(external["framing_errors"]) == 0,
        "unreliable_capture",
    )
    margin = _natural(external["relative_error_bound_us"])
    begin, end = mcu["open_us"], mcu["close_us"]
    left, right = _natural(external["start_us"]), _natural(external["stop_us"])
    _check(left + margin <= begin and end <= right - margin, "gate_not_covered")
    previous = None
    request = bytearray()
    received = bytearray()
    _check(isinstance(external["bytes"], list) and external["bytes"], "missing_bytes")
    for row in external["bytes"]:
        n = _natural(row["index"])
        first, stop = _natural(row["start_us"]), _natural(row["stop_us"])
        _check(left <= first < stop <= right, "invalid_byte_timing")
        _check(previous is None or n == previous + 1, "byte_gap")
        previous, left = n, stop
        v = _natural(row["value"])
        _check(v <= 255 and row["direction"] in ("tx", "rx"), "invalid_byte")
        if stop + margin < begin or end < first - margin:
            continue
        _check(begin <= first - margin and stop + margin <= end, "ambiguous_boundary")
        if row["direction"] == "tx":
            _check(not received, "unexpected_transmission")
            request.append(v)
        else:
            received.append(v)
    _check(request and received, "incomplete_transaction")
    return bytes(request), bytes(received)


def _frames(stream):
    """Parse every byte, including prefixed FF headers. Never skip unexplained data."""
    i = 0
    while i < len(stream):
        start = i
        while i < len(stream) and stream[i] == 255:
            i += 1
        _check(i - start >= 2, "unframed_bytes")
        _check(i + 2 <= len(stream), "truncated_header")
        size = stream[i + 1]
        _check(2 <= size <= 28, "unsupported_length")
        stop = i + size + 2
        _check(stop <= len(stream), "truncated_packet")
        body = stream[i:stop]
        yield body, sum(body) % 256 == 255
        i = stop


def _combine(rows):
    flags = {
        "full_seen": False,
        "duplicate": False,
        "duplicate_full": False,
        "bad_checksum_seen": False,
        "invalid_position_seen": False,
        "possible_read_echo": False,
        "first_abnormal_pair": None,
        "header_or": None,
        "status_or": None,
        "common_bits_same_packet": None,
        "fields_differed": None,
        "short_header_or": None,
        "other_length_header_or": None,
    }
    seen = 0
    for row in rows:
        if not row["checksum_ok"]:
            flags["bad_checksum_seen"] = True
            continue
        seen += 1
        header = row["header"]
        if row["kind"] == "full":
            status = row["status65"]
            flags["duplicate_full"] |= flags["full_seen"]
            flags["full_seen"] = True
            flags["invalid_position_seen"] |= row["invalid_position"]
            flags["fields_differed"] = bool(
                flags["fields_differed"] or header != status
            )
            if flags["first_abnormal_pair"] is None and (header or status):
                flags["first_abnormal_pair"] = [header, status]
            for key, bits in (
                ("header_or", header),
                ("status_or", status),
                ("common_bits_same_packet", header & status),
            ):
                flags[key] = (flags[key] or 0) | bits
        else:
            key = (
                "short_header_or"
                if row["kind"] == "short"
                else "other_length_header_or"
            )
            flags[key] = (flags[key] or 0) | header
            flags["possible_read_echo"] |= row["kind"] == "possible_read_echo"
    flags["duplicate"] = seen > 1
    return flags


def _read(request, received):
    commands = list(_frames(request))
    _check(len(commands) == 1, "multiple_requests")
    query, ok = commands[0]
    # Broadcast synchronous read of addresses 56 through 65, known joint order.
    _check(
        ok and query[:5] == bytes((254, 19, 130, 56, 10)) and tuple(query[5:-1]) == IDS,
        "unexpected_request",
    )
    rows = {axis: [] for axis in IDS}
    echoes = 0
    first_full = []
    for body, valid in _frames(received):
        if body == query:
            echoes += 1
            continue
        axis, length, code = body[:3]
        _check(axis in rows, "unrecognized_address")
        full = length == 12
        if not valid:
            kind = "checksum_error"
        elif full:
            kind = "full"
            if axis not in first_full:
                first_full.append(axis)
        elif length == 2:
            kind = "short"
        elif length == 4 and code == 2:
            kind = "possible_read_echo"
        else:
            kind = "other"
        rows[axis].append(
            {
                "length": length,
                "kind": kind,
                "checksum_ok": valid,
                "header": code if valid else None,
                "status65": body[12] if valid and full else None,
                "invalid_position": int.from_bytes(body[3:5], "little") > 4095
                if valid and full
                else None,
            }
        )
    _check(any(rows.values()), "no_axis_response")
    # DQO2 does not retain the order of interleaved replies from different axes.
    # Keep this wire-only observation separate from the field comparison.
    order = None if len(first_full) != len(IDS) else tuple(first_full) == IDS
    return rows, echoes, order


def review(record):
    """Compare a single observed transaction, never synthesized or merged DQO2 slots."""
    result = {
        "comparison": "unknown",
        "retained_fields_comparison": "unknown",
        "reason": None,
        "axes": [],
        "request_ownership": None,
        "wire_first_full_in_request_order": None,
        "hardware_clearance": False,
        "root_cause": None,
        "external_provenance_verified": False,
    }
    try:
        _check(record["schema"] == SCHEMA, "unsupported_schema")
        mcu = record["mcu"]
        axes = _latch(mcu)
        _check(record.get("external") is not None, "missing_external_capture")
        wire, echoes, order = _read(*_window(mcu, record["external"]))
        findings = []
        for i, axis in enumerate(IDS):
            observed = _combine(wire[axis])
            latched = axes[axis]
            changes = sorted(k for k in latched if observed[k] != latched[k])
            # Preserve unknown register 65 if missing on either side. Repeated
            # replies can only be compared through the fields DQO2 retained.
            if any(
                not x["full_seen"] or x["duplicate_full"] for x in (observed, latched)
            ):
                status = "unknown"
            else:
                status = (
                    "agree"
                    if observed["status_or"] == latched["status_or"]
                    else "different"
                )
            findings.append(
                {
                    "axis_index": i,
                    "packets": wire[axis],
                    "wire": observed,
                    "latched": latched,
                    "differing_fields": changes,
                    "single_status65_comparison": status,
                }
            )
        differing = sum(bool(r["differing_fields"]) for r in findings)
        missing = sum(
            not r["wire"]["full_seen"] or not r["latched"]["full_seen"]
            for r in findings
        )
        retained = "different" if differing else "agree"
        result.update(
            axes=findings,
            differing_axes=differing,
            axes_without_paired_full=missing,
            possible_broadcast_echoes=echoes,
            wire_first_full_in_request_order=order,
            comparison="unknown" if missing else retained,
            reason="missing_full_reply" if missing else None,
            retained_fields_comparison=retained,
            scope="retained_window_fields_only",
        )
    except _Gap as exc:
        result["reason"] = str(exc)
    except (ValueError, KeyError, TypeError, IndexError, AttributeError, OverflowError):
        result["reason"] = "invalid_or_incomplete_record"
    return result
