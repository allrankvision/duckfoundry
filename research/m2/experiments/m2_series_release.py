"""Cross-check a complete device-shaped series with raw release captures.

Offline only. Each episode is (UART JSON bytes, edge CSV bytes, observer
metadata JSON bytes, stop-join manifest). window_seq denotes first RESTORE,
trigger_wire_us is the same sample on the unwrapped MCU clock. The first
sample fixes the wrap count. Require one build digest and session throughout.
External support input means observed safe support, not manual assistance.
Timing consistency never authenticates provenance, torque or physical stop.
"""
import argparse
import json
from pathlib import Path
import re

import m2_stand_audit as stand
import m2_stop_join as join

base = stand.base
require = join.require
U32 = 1 << 32


def _interval(f, w, times, start, end, low, high):
    """Count only a terminal run of fresh observations, with no interpolation."""
    first = last = None
    for i in range(start, end + 1):
        row, obs = f[i], w[i]
        clock = base._device_clock((row["sample_us"], row["imu_us"], row["ns"],
                                    obs["observed_us"], obs["stamp_ns"]), row, obs)
        earliest = times[i] - max(base._delta(clock[0], clock[k]) for k in (1, 3, 5))
        if (earliest < low or times[i] > high or row["imu_us"] == f[i-1]["imu_us"]):
            first = last = None
            continue
        if first is None:
            first = clock
        last = clock
    return 0 if first is None else base._common_dwell(first, last)


def _boundary(previous_end, previous_error, rise, trigger, current_error):
    """All axes were observed low through previous_end. A request to
    enable is not a measured rise. Distinguish an unverified restart
    from overlapping, mutually exclusive external output observations.
    """
    gap = trigger - previous_end
    margin = previous_error + current_error
    before_rise = rise - previous_end
    reason = None
    if gap < -margin:
        reason = "contradictory_output_windows"
    elif gap <= margin:
        reason = "uncertain_output_order"
    elif before_rise <= previous_error:
        reason = "restart_not_separated"
    return dict(rise_minus_tail_us=[before_rise-previous_error, before_rise+previous_error],
                trigger_minus_tail_us=[gap-margin, gap+margin], blocker=reason)


def review(feedback, observations, episodes, *, session, build, first_us, synthetic):
    f, w = list(feedback), list(observations)
    report = stand.review(f, w, source="device", session=session)
    if synthetic is True:
        report["source"] = "synthetic_device_format"
    result = dict(series=report, releases=[], boundaries=[], blockers=list(report["blockers"]),
                  timing_compatible=False, hardware_clearance=False,
                  physical_release_verified=False, real_acceptance=False,
                  source_authenticated=False, synthetic=synthetic)
    if result["blockers"]:
        return result
    try:
        require(type(synthetic) is bool, "source")
        require(type(build) is str and re.fullmatch("[0-9a-f]{64}", build)
                and all(r["build_sha256"] == build for r in f), "build")
        require(join.number(first_us) % U32 == f[0]["sample_us"], "origin")
        times = [first_us]
        for prev, row in zip(f, f[1:]):
            times.append(times[-1] + base._delta(row["sample_us"], prev["sample_us"]))
        index = {row["seq"]: i for i, row in enumerate(f)}
        require(len(index) == len(f), "ambiguous_sequence")
        seen, traces = set(), set()
        prior = None
        require(len(episodes) == len(report["cycles"]), "release_count")
        for cycle, episode in zip(report["cycles"], episodes, strict=True):
            start, end = index[cycle["off_seq"]], index[cycle["end_seq"]]
            uart, edges, metadata, manifest = episode
            item = join.review(uart, edges, metadata, manifest)
            require("invalid" not in item, item.get("invalid"))
            require(item["source"] == ("synthetic" if synthetic else "independent_uart"), "source")
            require(manifest["session"] == session and manifest["build_sha256"] == build
                    and item["epoch"] == f[start]["epoch"]
                    and item["window_seq"] == cycle["off_seq"]
                    and manifest["trigger_wire_us"] == times[start], "release_binding")
            require(item["capture"] not in seen and manifest["edges_sha256"] not in traces,
                    "reused_capture")
            seen.add(item["capture"])
            traces.add(manifest["edges_sha256"])
            require(item["reply_rx_checked"] and not item["uart_problems"]
                    and all(axis["reply"] == "single_zero" for axis in item["axes"].values()),
                    "unresolved_reply")
            require(item["support_high_throughout"] and item["all_fell_and_low_3s"],
                    "unresolved_outputs")
            # Absolute packet times and observer-relative transitions belong to
            # different clocks. Clip both ends by their declared uncertainty.
            wire = json.loads(uart)
            meta = json.loads(metadata)
            error = item["combined_error_us"]
            # Use the full external tail, not its intersection with the
            # shorter UART file. A low indication can outlast that file.
            if prior is not None:
                prep = index[cycle["start_seq"]]
                rise = next(j for j in range(prep, start) if f[j]["enabled"])
                boundary = _boundary(*prior, times[rise], times[start], error)
                result["boundaries"].append(dict(next_rise_seq=f[rise]["seq"], **boundary))
                if boundary["blocker"]:
                    result["blockers"].append(boundary["blocker"])
            observer_end = times[start] + meta["end_us"] - manifest["trigger_observer_us"]
            prior = observer_end, error
            last_reply = max(stop for _, stop, direction, body, _ in join.wire.packets(wire)
                             if direction == "rx" and len(body) == 5)
            last_fall = (item["low_tail"]["last_fall_bounds_us"][1]
                         - meta["relative_error_bound_us"])
            low = max(last_reply, times[start] + last_fall) + error
            high = min(wire["stop_us"], observer_end) - error
            dwell = _interval(f, w, times, start, end, low, high)
            result["releases"].append(dict(off_seq=cycle["off_seq"], capture=item["capture"],
                                           earliest_credit_us=low-times[start],
                                           last_covered_us=high-times[start],
                                           common_us=dwell))
            if dwell < 3_000_000:
                result["blockers"].append("short_release_overlap")
        result["timing_compatible"] = not result["blockers"]
    except (ValueError, TypeError, KeyError, IndexError, OverflowError) as exc:
        result["blockers"].append(str(exc) if isinstance(exc, ValueError) else "missing_evidence")
    return result


def load(root):
    """Read a separate manifest and every raw artifact, never a cached verdict."""
    meta = json.loads((root / "series.json").read_bytes())
    folders = sorted((root / "episodes").iterdir())
    require([d.name for d in folders] == [f"{i+1:04}" for i in range(len(folders))],
            "episode_order")
    episodes = []
    for folder in folders:
        episodes.append(((folder / "uart.json").read_bytes(),
                         (folder / "edges.csv").read_bytes(),
                         (folder / "metadata.json").read_bytes(),
                         json.loads((folder / "manifest.json").read_bytes())))
    return review(json.loads((root / "feedback.json").read_bytes()),
                  json.loads((root / "observations.json").read_bytes()), episodes, **meta)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    try:
        report = load(parser.parse_args().root)
    except (ValueError, OSError, TypeError, KeyError) as exc:
        parser.error(str(exc))
    print(json.dumps(report, allow_nan=False, indent=2))
    raise SystemExit(0 if report["timing_compatible"] else 1)
