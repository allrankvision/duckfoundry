"""Offline comparison of an independent supply trace with a BIT1 observation.

Input v1 contains a feedback event, a sampling plan, and an optional external
record. See the synthetic example in test_m2_supply_trace.py. All microseconds
are unwrapped MCU acquisition times in one epoch. Marker bounds must cover
the actual independent sample edge, including quantization and instrument delay.
Never substitute host receive times, nominal sampling rates or bus telemetry.

The comparison brackets two feedback observations, not the physical start or
end of a fault. No physical voltage threshold, clearance or diagnosis is inferred.
"""

import argparse
import itertools
import json
from bisect import bisect_left
from pathlib import Path


class Rejected(ValueError):
    """An evidence gap. Only stable reason codes may enter the shared result."""


def require(condition, reason):
    if not condition:
        raise Rejected(reason)


def integer(value, minimum=0):
    require(type(value) is int and value >= minimum, "invalid_integer")
    return value


def reference(value):
    require(isinstance(value, str) and value.strip(), "missing_evidence_reference")
    return value


def alarm_interval(event):
    reference(event["capture"])
    integer(event["epoch"])
    integer(event["axis"])
    previous, current = event["previous"], event["current"]
    for row in (previous, current):
        require(row["valid"] is True, "unverified_feedback")
        # Legacy snapshots used 255 for missing status. Never turn that into BIT1.
        require(integer(row["code"]) < 255, "invalid_status")
        require(integer(row["seq"]) < 2**32, "invalid_sequence")
    require((current["seq"] - previous["seq"]) % 2**32 == 1, "feedback_gap")
    require(not previous["code"] & 2 and current["code"] & 2, "no_bit1_onset")
    start, stop = integer(previous["mcu_us"]), integer(current["mcu_us"])
    require(start < stop, "nonmonotonic_feedback")
    return start, stop


def sample_bounds(trace):
    """Bound by measured bracketing edges. Do not interpolate between clocks."""
    require(trace["kind"] == "independent_axis_supply", "not_independent_supply")
    require(trace["sync"] == "sample_edges_on_mcu", "unverified_sync")
    reference(trace["sync_evidence"])
    reference(trace["calibration_evidence"])
    integer(trace["absolute_error_mv"])
    markers = trace["markers"]
    require(isinstance(markers, list) and len(markers) >= 2, "insufficient_markers")
    indexes, bounds = [], []
    for marker in markers:
        require(marker["valid"] is True, "invalid_marker")
        index = integer(marker["index"])
        low, high = integer(marker["low_us"]), integer(marker["high_us"])
        require(low <= high, "invalid_marker")
        if indexes:
            require(index > indexes[-1] and low > bounds[-1][1], "unordered_markers")
        indexes.append(index)
        bounds.append((low, high))
    samples = trace["samples"]
    require(isinstance(samples, list) and samples, "missing_samples")
    first = integer(samples[0]["index"])
    for offset, sample in enumerate(samples):
        index = integer(sample["index"])
        require(index == first + offset, "noncontiguous_samples")
        require(
            sample["valid"] is True and sample["clipped"] is False, "invalid_sample"
        )
        require(indexes[0] <= index <= indexes[-1], "clock_extrapolation")
        j = bisect_left(indexes, index)
        if indexes[j] == index:
            low, high = bounds[j]
        else:
            low, high = bounds[j - 1][0], bounds[j][1]
        yield low, high, integer(sample["mv"])


def review(record):
    """Summarize only fully covered periods. Output contains no input identifiers."""
    result = {
        "schema": "duckfoundry.supply-review/v1",
        "coverage": "unknown",
        "provenance_verified": False,
        "root_cause": None,
        "supply_normal": None,
        "hardware_damage": None,
    }
    try:
        require(record["schema"] == "duckfoundry.supply-evidence/v1", "wrong_schema")
        event = record["event"]
        left, right = alarm_interval(event)
        result["feedback_interval_us"] = right - left
        trace = record.get("external")
        require(trace is not None, "missing_independent_trace")
        require(
            reference(trace["capture"]) == event["capture"]
            and integer(trace["axis"]) == event["axis"]
            and integer(trace["epoch"]) == event["epoch"],
            "capture_mismatch",
        )
        plan = record["plan"]
        start = left - integer(plan["before_us"], 1)
        end = right + integer(plan["after_us"], 1)
        require(
            right - left <= integer(plan["max_feedback_gap_us"], 1),
            "feedback_too_sparse",
        )
        points = list(sample_bounds(trace))
        require(points[0][1] <= start and points[-1][0] >= end, "window_not_bracketed")
        # Include bounding samples on either side, even when outside the window.
        lo = max(i for i, (_, high, _) in enumerate(points) if high <= start)
        hi = next(i for i, (low, _, _) in enumerate(points) if low >= end)
        # For a lower bound include every baseline sample that *could* be in
        # the period, even a low outlier straddling either boundary. Only a
        # definite within-interval sample may establish a drop.
        possible_before = [mv for low, high, mv in points if low < left and high >= start]
        points = points[lo : hi + 1]
        # Integer midpoint rounded down. A nominal period cannot bound a gap.
        uncertainty = max((high - low + 1) // 2 for low, high, _ in points)
        gap = max(b[1] - a[0] for a, b in itertools.pairwise(points))
        result.update(clock_error_bound_us=uncertainty, sample_gap_bound_us=gap)
        require(
            uncertainty <= integer(plan["max_clock_error_us"]), "clock_too_uncertain"
        )
        require(gap <= integer(plan["max_sample_gap_us"], 1), "samples_too_sparse")
        windows = {"before": [], "between_feedback": [], "after": []}
        assigned = []
        for low, high, mv in points:
            if start <= low and high < left:
                windows["before"].append(mv)
            elif left <= low and high <= right:
                windows["between_feedback"].append(mv)
            elif right < low and high <= end:
                windows["after"].append(mv)
            else:
                continue
            assigned.append((low, high))
        require(all(windows.values()), "ambiguous_or_empty_period")
        error = trace["absolute_error_mv"]
        result.update(
            coverage="aligned_samples_only",
            absolute_error_mv=error,
            assigned_sample_gap_bound_us=max(
                b[1] - a[0] for a, b in itertools.pairwise(assigned)
            ),
            possible_before_minimum_mv=min(possible_before),
            periods={
                key: {"samples": len(v), "minimum_mv": min(v), "maximum_mv": max(v)}
                for key, v in windows.items()
            },
            unassigned_or_bracketing_samples=len(points)
            - sum(map(len, windows.values())),
            # Compare minima of observed samples only. A faster dip may be missed.
            minimum_drop_lower_bound_mv=max(
                0, min(possible_before) - min(windows["between_feedback"]) - 2 * error
            ),
        )
    except Rejected as exc:
        result["reason"] = str(exc)
    except (KeyError, TypeError, IndexError, AttributeError):
        result["reason"] = "incomplete_evidence"
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("record", type=Path)
    print(
        json.dumps(
            review(json.loads(parser.parse_args().record.read_text())),
            indent=2,
            allow_nan=False,
        )
    )
