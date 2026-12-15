"""Describe a matched bench comparison. No transport or actuator commands.

One block compares two tagged physical samples at each of two levels of
one factor. The bus address stays fixed. Each cell is a distinct recording.
A pattern is an observation in this block only. It cannot establish a defect.
"""

from collections import Counter
from itertools import product
from re import fullmatch

FACTORS = ("station", "harness", "supply_path", "controller_build")
FIXED = (
    "model",
    "servo_build",
    "calibration_method",
    "load_protocol",
    "temperature_band",
)
U32 = 1 << 32


def _label(value):
    return (
        type(value) is str and value.strip() == value and value not in ("", "unknown")
    )


def _uint(value, bound):
    return type(value) is int and 0 <= value < bound


def _outcome(samples, duration, max_interval):
    """Stop at the first alarm. Never extend a short negative control."""
    if type(samples) is not list or len(samples) < 2:
        return "missing_observation", None
    elapsed = 0
    previous = None
    for i, row in enumerate(samples):
        if type(row) is not dict:
            return "invalid_observation", None
        seq, t, wire, decoded = (
            row.get(k) for k in ("seq", "sample_us", "reply_status", "decoded_status")
        )
        if not (
            _uint(seq, U32)
            and _uint(t, U32)
            and _uint(wire, 256)
            and _uint(decoded, 256)
        ):
            return "invalid_observation", None
        if previous is not None:
            dt = (t - previous[1]) % U32
            if (seq - previous[0]) % U32 != 1 or not 0 < dt <= max_interval:
                return "observation_gap", None
            elapsed += dt
        previous = (seq, t)
        if row.get("unique_checked_reply") is not True or wire != decoded:
            return "reply_uncertain", elapsed
        if row.get("independent_supply_ok") is not True:
            return "supply_uncertain", elapsed
        if wire:
            if i != len(samples) - 1 or elapsed > duration or wire != 2:
                return "unmatched_alarm", elapsed
            return "bit1", elapsed
    if elapsed < duration:
        return "short_control", elapsed
    if elapsed >= duration + max_interval:
        return "exposure_mismatch", elapsed
    return "no_event_observed", elapsed


def contrast(plan, trials):
    """Compare one complete 2x2 block, never count missing cells as clean."""
    if type(plan) is not dict or type(trials) is not list:
        raise ValueError("Invalid comparison")
    factor = plan.get("factor")
    duration, step = plan.get("duration_us"), plan.get("max_interval_us")
    if factor not in FACTORS or not (
        _uint(duration, U32 // 2) and _uint(step, U32 // 2) and 0 < step < duration
    ):
        raise ValueError("Invalid factor or exposure")
    for key in ("unit_tags", "levels"):
        values = plan.get(key)
        if (
            type(values) is not list
            or len(values) != 2
            or not all(map(_label, values))
            or values[0] == values[1]
        ):
            raise ValueError("Expected two distinct labels")
    units, levels = plan["unit_tags"], plan["levels"]
    if any(not fullmatch(r"unit-[a-zA-Z0-9_-]+", tag) for tag in units):
        raise ValueError("Use separate physical tags, never a bus address")
    fixed = tuple(k for k in (*FACTORS, *FIXED) if k != factor)
    if not all(_label(plan.get(k)) for k in fixed) or not _uint(
        plan.get("bus_id"), 254
    ):
        raise ValueError("Incomplete matched conditions")
    seen = set()
    cells = {}
    reasons = set()
    for trial in trials:
        if type(trial) is not dict:
            raise ValueError("Expected a trial")
        recording = trial.get("recording_sha256")
        if (
            type(recording) is not str
            or not fullmatch(r"[0-9a-f]{64}", recording)
            or recording in seen
        ):
            raise ValueError("Missing or reused recording")
        seen.add(recording)
        tag, level = trial.get("unit_tag"), trial.get(factor)
        if tag not in units or level not in levels:
            raise ValueError("Unexpected comparison cell")
        cell = (units.index(tag), levels.index(level))
        if cell in cells:
            raise ValueError("Duplicate comparison cell")
        if not _uint(trial.get("bus_id"), 254) or any(
            trial.get(k) != plan[k] for k in (*fixed, "bus_id")
        ):
            reasons.add("conditions_changed")
        if trial.get("physical_tag_verified") is not True:
            reasons.add("physical_identity_missing")
        outcome, elapsed = _outcome(trial.get("samples"), duration, step)
        if outcome not in ("bit1", "no_event_observed"):
            reasons.add(outcome)
        cells[cell] = {
            "unit_index": cell[0],
            "level_index": cell[1],
            "outcome": outcome,
            "elapsed_us": elapsed,
        }
    if len(cells) != 4:
        reasons.add("incomplete_block")
    pattern = "inconclusive"
    if not reasons:
        events = {key for key, c in cells.items() if c["outcome"] == "bit1"}
        if not events:
            pattern = "not_reproduced"
        for i in (0, 1):
            if events == set(product([i], range(2))):
                pattern = f"unit_index_{i}_only"
            if events == set(product(range(2), [i])):
                pattern = f"{factor}_index_{i}_only"
    return {
        "factor": factor,
        "pattern": pattern,
        "cells": [cells[k] for k in sorted(cells)],
        "blockers": sorted(reasons),
        "source_authenticated": False,
        "root_cause": None,
        "hardware_clearance": False,
        "real_acceptance": False,
    }


def historical_coverage(summary):
    """The address-only archive cannot supply matched physical identities."""
    if (
        type(summary) is not dict
        or summary.get("schema") != "duckfoundry.bit1-control-summary/v1"
    ):
        raise ValueError("Not a BIT1 summary")
    if (
        type(summary.get("axes")) is not list
        or type(summary.get("cross_group_controls_per_onset")) is not list
    ):
        raise ValueError("Missing onset inventory")
    for row in summary["axes"]:
        if (
            type(row) is not dict
            or not _uint(row.get("id"), 254)
            or not _uint(row.get("onsets"), U32)
        ):
            raise ValueError("Invalid onset count")
    for row in summary["cross_group_controls_per_onset"]:
        if (
            type(row) is not dict
            or not _uint(row.get("id"), 254)
            or "same_known_phase_frames" not in row
        ):
            raise ValueError("Missing control count")
        same = row["same_known_phase_frames"]
        if same is not None and (
            not _uint(same, U32)
            or not _uint(row.get("clean_frames"), U32)
            or same > row["clean_frames"]
            or row.get("phase") not in ("rise", "hold", "descent", "seated")
        ):
            raise ValueError("Invalid control count")
    counts = Counter(x["id"] for x in summary["cross_group_controls_per_onset"])
    inventory = {x["id"]: x["onsets"] for x in summary["axes"]}
    if (
        len(inventory) != len(summary["axes"])
        or not counts.keys() <= inventory.keys()
        or any(counts[a] != n for a, n in inventory.items())
    ):
        raise ValueError("Inconsistent onset inventory")
    return {
        "address_onsets": sum(counts.values()),
        "addresses_with_onsets": len(counts),
        "same_phase_control_available": sum(
            (r["same_known_phase_frames"] or 0) > 0
            for r in summary["cross_group_controls_per_onset"]
        ),
        "physical_comparisons_supported": 0,
        "follows_physical_unit": None,
        "root_cause": None,
        "hardware_clearance": False,
        "real_acceptance": False,
    }


def read_block(folder):
    """Bind trial data to the predeclared plan and verify recorded file digests.

    Local JSON files must use unique keys. Digest checks detect changed or
    reused recordings, not false declarations or fabricated identities.
    """
    import hashlib
    import json

    def unique(pairs):
        result = dict(pairs)
        if len(result) != len(pairs):
            raise ValueError("Duplicate JSON key")
        return result

    plan_bytes = (folder / "plan.json").read_bytes()
    plan = json.loads(plan_bytes, object_pairs_hook=unique)
    plan_id = hashlib.sha256(plan_bytes).hexdigest()
    manifest = json.loads(
        (folder / "recordings.json").read_bytes(), object_pairs_hook=unique
    )
    if type(manifest) is not list or len(manifest) > 4:
        raise ValueError("Expected one block")
    trials = []
    for digest in manifest:
        if type(digest) is not str or not fullmatch(r"[0-9a-f]{64}", digest):
            raise ValueError("Invalid recording name")
        raw = (folder / (digest + ".json")).read_bytes()
        if hashlib.sha256(raw).hexdigest() != digest:
            raise ValueError("Recording digest mismatch")
        row = json.loads(raw, object_pairs_hook=unique)
        if (
            type(row) is not dict
            or row.get("plan_sha256") != plan_id
            or "recording_sha256" in row
        ):
            raise ValueError("Incorrect recording binding")
        trials.append(dict(row, recording_sha256=digest))
    return contrast(plan, trials)


if __name__ == "__main__":
    import argparse
    import json
    from pathlib import Path

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "archive",
        type=Path,
        help="BIT1 v1 summary file or a local directory of matched trials",
    )
    path = parser.parse_args().archive
    report = (
        read_block(path)
        if path.is_dir()
        else historical_coverage(json.loads(path.read_bytes()))
    )
    print(json.dumps(report, indent=2, allow_nan=False))
