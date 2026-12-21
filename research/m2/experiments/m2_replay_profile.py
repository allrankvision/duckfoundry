"""Replay metadata only. Never write a gain or contact setting to hardware."""

import hashlib

import numpy as np

_DIAG = "76729658da3408889a83746dbcf6b8b65312fc33cde6504f9bafed5968cc48dd"
_YAW = "a9db9e1f7aecea0d9ed8df557f879a692ba79ab0dad4deed6b65d7b2a4344319"
_PINS = {
    "diag01": (_DIAG, 5, 21),
    "diag02": (_DIAG, 5, 21),
    "yaw01": (_YAW, 4, 21),
    "yaw02": (_YAW, 4, 21),
    "charge10": (
        "6cb44a36ca83124c43a37dc77b8b6ee97e775eb69466c321fb38a37dc565aa3e",
        5,
        24,
    ),
    "charge12": (
        "ae9aa7a61cf44fe992deb3efa2233b5d3c9664c78029934a67b006c975dd3467",
        5,
        24,
    ),
    "charge15": (
        "c225f1ed54a0c6306f6a28409b4f421a98e6ab08cc4e033fb3d56dabe3989f20",
        5,
        21,
    ),
}
_IDS = frozenset((*range(10, 15), *range(20, 25), *range(30, 34)))


def model_gains(name, header, policy_ids):
    """Map the archived proportional schedule to simulation order, excluding jaw."""
    if name not in _PINS or hashlib.sha256(header).hexdigest() != _PINS[name][0]:
        raise ValueError("unverified replay header")
    if len(policy_ids) != 14 or set(policy_ids) != _IDS:
        raise ValueError("unexpected simulated axes")
    _, yaw, pitch = _PINS[name]
    return np.array(
        [yaw if j == 32 else pitch if j in (12, 14, 22, 24) else 24 for j in policy_ids]
    )


def phase_errors(target, measured, predicted, hold):
    """Compare bus-ordered trajectories by sample index at nominal 100 Hz."""
    arrays = [np.asarray(x, dtype=float) for x in (target, measured, predicted)]
    goal, device, model = arrays
    if (
        goal.ndim != 2
        or goal.shape[1] != 15
        or any(x.shape != goal.shape or not np.all(np.isfinite(x)) for x in arrays)
        or type(hold) is not int
        or hold < 914
        or hold + 1000 > len(goal)
    ):
        raise ValueError("incomplete phase coverage")
    spans = {
        "mid": (hold - 600, hold - 400),
        "last": (hold - 200, hold),
        "hold0": (hold, hold + 100),
        "steady": (hold + 200, hold + 1000),
    }
    result = {}
    for label, (start, end) in spans.items():
        # Compare raw recorded targets to both responses. Lag experiments
        # change the simulated actuation, never the reference time base.
        s = slice(start, end)
        result[label] = {
            "measured_minus_target": (device[s] - goal[s]).mean(0),
            "model_minus_target": (model[s] - goal[s]).mean(0),
            "mae": abs(device[s] - model[s]).mean(0),
        }
    return result
