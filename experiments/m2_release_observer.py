"""Causal velocity and IMU processing from the M2 free-release study (offline).

All time arrays use seconds. Last joint time is the first disabled frame at
t=0. Angles are in degrees and gyro values are corrected body rates in deg/s.
The deployment filter is supplied by the caller, independent of board I/O.
"""

from dataclasses import dataclass

import numpy as np

POLICY_IDS = (*range(10, 15), *range(30, 34), *range(20, 25))
UNIT = 360.0 / 4095


@dataclass(frozen=True)
class Start:
    # Only measurements up to and including the first disabled feedback.
    t: np.ndarray
    q: np.ndarray
    g: np.ndarray
    imu: np.ndarray
    gyro: np.ndarray
    cal: dict


def velocity(start, method, ms=40):
    """Angular rate in body axes, joint rate in policy order, both rad/s."""
    if method not in ("zero", "gyro", "slope", "feet", "robust", "drift"):
        raise ValueError(method)
    if method == "zero":
        return np.zeros(3), np.zeros(len(POLICY_IDS))
    if method == "gyro":
        return np.radians(start.gyro[-1]), np.zeros(len(POLICY_IDS))
    # Do not over-weight duplicate packets with an identical source IMU stamp.
    mask = (start.imu >= start.imu[-1] - ms / 1000) & np.r_[
        True, np.diff(start.imu) > 0
    ]
    omega = np.median(start.gyro[mask], axis=0)
    select = start.t >= -ms / 1000
    t = start.t[select]
    if len(t) < 3 or np.any(np.diff(t) <= 0):
        raise ValueError("Short prefix")
    q = start.q[select]
    if method in ("robust", "drift"):
        a, b = np.triu_indices(len(t), 1)
        speed = np.median((q[b] - q[a]) / (t[b] - t[a])[:, None], axis=0)
        speed[np.ptp(q, axis=0) < 1.5 * UNIT] = 0
    else:
        centered = t - t.mean()
        speed = centered @ q / (centered @ centered)
    return np.radians(omega), np.radians(speed)


def quantize(cal, acc, gyro):
    a = np.rint((acc - cal["acc_offset_ms2"]) * (16384 / 9.8))
    b = np.rint((gyro + cal["gyro_zero_dps"]) * 32)
    return np.clip(a, -32768, 32767), np.clip(b, -32768, 32767)


def fuse(start, times, acc, gyro, *, proc, imu):
    """Run the archived filter at unique IMU source times, seeded by the last observation."""
    filt = proc.SignalFilter(
        imu.ImuCorrection(dict(start.cal, frame=imu.FRAME, version=2))
    )
    if filt.gravity_tau_s != 0.3 or filt.gyro_alpha != 0.5:
        raise ValueError("Filter mismatch")
    if (
        len(times) == 0
        or acc.shape != (len(times), 3)
        or gyro.shape != (len(times), 3)
        or not all(np.isfinite(v).all() for v in (times, acc, gyro))
    ):
        raise ValueError("Invalid IMU trace")
    if times[0] <= start.imu[-1] or np.any(np.diff(times) <= 0):
        raise ValueError("Non-unique clock")
    a, b = quantize(
        start.cal, np.vstack([start.g * 9.8, acc]), np.vstack([start.gyro[-1], gyro])
    )
    values = []
    for i, t in enumerate(np.r_[start.imu[-1], times]):
        y = filt.update(
            a[i] * 9.8 / 16384,
            b[i] / 32,
            [0.0] * 15,
            [0.0] * 15,
            timestamp=t + 1,
            imu_timestamp=t + 1,
        )
        if not y["imu_fusion_updated"]:
            raise ValueError("Fusion did not advance")
        if i == 0:
            # Gravity is the sole recurrent state used to update gravity.
            filt._imu._gravity = start.g.tolist()
        else:
            values.append(y["grav"])
    return np.array(values)
