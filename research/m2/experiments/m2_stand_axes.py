"""Offline fixed-record sensitivity. No control or IMU filtering interface."""

from bisect import bisect_left

import numpy as np
from m2_settling import require


def components(gravity, gyro):
    """Yaw about estimated up, pitch about projected body Y, roll completes basis."""
    g, w = (np.asarray(x, dtype=float) for x in (gravity, gyro))
    require(
        g.ndim == 2
        and g.shape[1] == 3
        and len(g)
        and g.shape == w.shape
        and np.isfinite(g).all()
        and np.isfinite(w).all(),
        "bad vectors",
    )

    def unit(v):
        n = np.linalg.norm(v, axis=1)
        require((n > 1e-8).all() and np.isfinite(n).all(), "degenerate basis")
        return v / n[:, None]

    up = unit(-g)
    roll = unit(np.cross([0, 1, 0], up))
    pitch = np.cross(up, roll)
    return np.einsum("ijk,ik->ij", np.stack([roll, pitch, up], 1), w)


def best_windows(rows):
    """Find each metric's independent minimum across admissible 10 s windows.

    Input is a continuous pre-timeout hold, including the qualification tick
    on success. 'still' must contain only the unchanged non-rate conditions.
    Zeroing a component is a mathematical lower bound at fixed other readings.
    """
    require(bool(rows), "empty hold")
    t, u = ([r[k] for r in rows] for k in ("held", "imu"))
    require(0 <= t[0] < 20000 and t[-1] < 12500000, "hold boundaries")
    for i, r in enumerate(rows):
        require(
            all(type(r[k]) is int for k in ("seq", "held", "sample", "imu"))
            and type(r["still"]) is bool
            and 0 <= r["sample"] - u[i] <= 20000
            and r["sample"] - t[i] == rows[0]["sample"] - t[0],
            "invalid clocks",
        )
        if i:
            require(
                r["seq"] == rows[i - 1]["seq"] + 1
                and 0 < t[i] - t[i - 1] <= 20000
                and 0 < u[i] - u[i - 1] <= 20000,
                "gap",
            )
    v = components([r["g"] for r in rows], [r["w"] for r in rows])
    rates = np.stack(
        [
            np.linalg.norm(v, axis=1),
            np.hypot(v[:, 0], v[:, 1]),
            np.hypot(v[:, 0], v[:, 2]),
        ],
        1,
    )
    gates = np.array([r["still"] for r in rows])
    result = {"windows": 0}
    for i in range(len(rows)):
        j = max(bisect_left(t, t[i] + 10000000), bisect_left(u, u[i] + 10000000))
        if j == len(rows):
            break
        if not gates[i : j + 1].all():
            continue
        result["windows"] += 1
        for axis, name in enumerate(("original", "without_vertical", "without_pitch")):
            peak = i + int(rates[i : j + 1, axis].argmax())
            value = float(rates[peak, axis])
            if name not in result or value < result[name]["dps"]:
                result[name] = {
                    "start": rows[i]["seq"],
                    "end": rows[j]["seq"],
                    "peak": rows[peak]["seq"],
                    "dps": value,
                }
    return result
