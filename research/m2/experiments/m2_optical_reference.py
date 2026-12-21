"""Offline planar yaw from three simultaneous square markers, no image I/O.

JSON input is a preregistered plan and three separate recordings, see the tests.
Each frame has IDs [0 body, 1 fixed floor, 2 head] in this order. Rectified
corners TL, TR, BR, BL in decoded marker axes, image y down, marker x forward,
positive yaw CCW. All planes must be parallel to the sensor or independently
rectified to similarity projections. Static mounting offsets are removed.
Independent truth is assumed exact; otherwise include its angular uncertainty
in slip_deg. qualified must also attest unique tracking, clock and setup.
Only sampled peak-to-peak angles are assessed, not continuous extrema or cause.

Bounds are external metrology inputs, not inferred from a small reprojection
residual. corner_px covers Euclidean localization, distortion and rectification
error per corner. slip_deg bounds each marker's mounting error from nominal.
speed_dps bounds each marker's apparent yaw rate including camera motion.
Times are exposure midpoints in one clock, not frame delivery times. timing_s
covers per-marker clock error, rolling readout and exposure half-width.
"""

import argparse
import json
from pathlib import Path

import numpy as np

PAIRS = {"body_floor": (0, 1), "head_floor": (2, 1), "head_body": (2, 0)}


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def array(value, shape):
    a = np.asarray(value)
    if isinstance(value, list) and len(shape) == 1:
        require(not any(isinstance(x, bool) for x in value), "boolean metadata")
    require(a.dtype.kind in "iuf" and a.shape == shape, "incomplete numeric data")
    a = a.astype(float)
    require(np.isfinite(a).all(), "nonfinite data")
    return a


def angles(points, error):
    # Fit the similarity transform by averaging all four oriented edges.
    z = points[..., 0] - 1j * points[..., 1]
    template = np.array([-1 + 1j, 1 + 1j, 1 - 1j, -1 - 1j]) / 2
    edge = (z @ template.conj()) / 2
    predicted = z.mean(axis=-1, keepdims=True) + edge[..., None] * template
    # Triangle inequality: point + centroid + fitted projection errors.
    require((abs(predicted - z) <= 3 * error + 1e-8).all(), "non-square or wrong order")
    length = abs(edge)
    # Four errors <= e imply edge-vector error <= sqrt(2)*e.
    radius = np.sqrt(2) * error
    require((length - radius >= 20).all(), "marker too small")
    return np.rad2deg(np.angle(edge)), np.rad2deg(np.arcsin(radius / length))


def measure(run, plan):
    n = plan["frames"]
    require(type(n) is int and n >= 3, "invalid frame count")
    require(
        run["setup"] == plan["setup"]
        and run["ids"] == [0, 1, 2]
        and all(type(i) is int for i in run["ids"]),
        "setup or marker IDs",
    )
    require(
        np.array_equal(array(run["seq"], (n,)), np.arange(n)), "frame loss or reorder"
    )
    points = array(run["corners"], (n, 3, 4, 2))
    t = array(run["mid_s"], (n, 3))
    speed, timing, noise, slip, gap = array(
        [
            plan[k]
            for k in ("speed_dps", "timing_s", "corner_px", "slip_deg", "max_gap_s")
        ],
        (5,),
    )
    require(min(speed, timing, noise, slip, gap) >= 0 and speed > 0, "invalid bounds")
    dt = np.diff(t, axis=0)
    require((dt > 0).all() and dt.max() <= gap, "time gap or reorder")
    yaw, error = angles(points, noise)
    error += slip + speed * (abs(t - t[:, :1]) + timing)
    # Evaluate at the nominal body exposure time. Refuse ambiguous unwraps.
    travel = dt[:, :1] * speed
    bound = travel + error[1:] + error[:-1]
    require((bound < 180).all(), "ambiguous angular step")
    yaw = np.rad2deg(np.unwrap(np.deg2rad(yaw), axis=0))
    require((abs(np.diff(yaw, axis=0)) <= bound + 1e-8).all(), "rate bound exceeded")
    result = {}
    for key, (i, j) in PAIRS.items():
        delta = yaw[:, i] - yaw[:, j]
        radius = error[:, i] + error[:, j]
        result[key] = (delta, radius)
    return points, result


@np.errstate(over="raise", invalid="raise", divide="raise")
def evaluate(data):
    """Independent rigid and known-motion controls must agree with their truth.

    Controls supply reference yaw in degrees at nominal body time (unwrapped
    body, floor, head). The known-relative control sets the resolution target.
    A missing bound, unqualified geometry or non-independent record is unknown.
    """
    try:
        plan = data["plan"]
        require(
            plan["qualified"] is True
            and isinstance(plan["setup"], str)
            and plan["setup"].strip(),
            "unqualified setup",
        )
        seen = set()
        captures = []
        for name in ("rigid", "known", "trial"):
            run = data[name]
            uid = run["take"]
            require(
                isinstance(uid, str) and uid.strip() and uid.strip() not in seen,
                "independent takes required",
            )
            seen.add(uid.strip())
            points, measured = measure(run, plan)
            require(
                not any(np.array_equal(points, p) for p in captures),
                "duplicate recording",
            )
            captures.append(points)
            if name == "trial":
                break
            truth = array(run["truth_deg"], (plan["frames"], 3))
            relative = np.ptp(truth[:, 2] - truth[:, 0])
            common = np.ptp(truth[:, 0] - truth[:, 1])
            if name == "rigid":
                require(relative < 1e-8 and common > 0, "missing rigid rotation")
                rigid_span = common
            else:
                require(
                    relative > 0,
                    "invalid known motion",
                )
                target = min(rigid_span, relative)
            for key, (i, j) in PAIRS.items():
                observed, radius = measured[key]
                residual = observed - (truth[:, i] - truth[:, j])
                # One unknown constant axis offset must fit the entire take.
                require(
                    max(residual - radius) <= min(residual + radius) + 1e-8,
                    "control outside bounds",
                )
                if key == "head_body":
                    require(
                        4 * max(radius) < (common if name == "rigid" else relative),
                        "control unresolved",
                    )
        results = {}
        for key, (y, radius) in measured.items():
            span = float(np.ptp(y))
            margin = float(2 * max(radius))
            low = max(0.0, span - margin)
            reason = (
                "below resolution"
                if 2 * margin >= target
                else "includes zero"
                if low <= 1e-8
                else None
            )
            results[key] = {
                "sampled_pp_deg": span,
                "interval_deg": [low, span + margin],
                "status": "unknown" if reason else "resolved",
                "reason": reason,
            }
        return {"status": results["head_body"]["status"], "pairs": results}
    except (KeyError, TypeError, ValueError, OverflowError, FloatingPointError) as exc:
        return {"status": "unknown", "reason": str(exc)}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("recording", type=Path)
    with np.errstate(all="raise"):
        print(
            json.dumps(
                evaluate(json.loads(parser.parse_args().recording.read_text())),
                allow_nan=False,
            )
        )
