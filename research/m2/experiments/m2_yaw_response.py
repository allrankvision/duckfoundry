"""Compare single-frequency phasors on separately timestamped offline records."""

import numpy as np


def harmonic(seconds, signal, hz):
    """Return complex peak amplitude relative to the caller's common time zero."""
    t = np.asarray(seconds, dtype=float)
    y = np.asarray(signal, dtype=float)
    if (
        t.ndim != 1
        or y.shape != t.shape
        or len(t) < 8
        or not np.isfinite(t).all()
        or not np.isfinite(y).all()
        or not np.isfinite(hz)
        or hz <= 0
        or not np.all(np.diff(t) > 0)
        or np.diff(t).max() * hz >= 0.5
        or (t[-1] - t[0]) * hz < 2
    ):
        raise ValueError("invalid or undersampled harmonic record")
    ph = 2 * np.pi * hz * t
    basis = np.column_stack((np.ones_like(t), t - t.mean(), np.cos(ph), np.sin(ph)))
    c, _, rank, _ = np.linalg.lstsq(basis, y, rcond=None)
    if rank != 4:
        raise ValueError("degenerate harmonic fit")
    return complex(c[2], -c[3])


def compare_pair(seconds, baseline, driven, reference, frequency):
    """Score a simulated pair on the historical gyro clock, without extrapolation.

    seconds is simulation time. baseline and driven contain angular velocities
    in degrees per second about world up. reference is (IMU times, projected rate).
    Compare complex residuals, not just response magnitude.
    """
    t = np.asarray(seconds, float)
    u, z = reference
    u = np.asarray(u, float)
    actual = harmonic(u, z, frequency)
    values = []
    for rate in (baseline, driven):
        harmonic(t, rate, frequency)
        if t[0] > u[0] or t[-1] < u[-1]:
            raise ValueError("incomplete time overlap")
        values.append(harmonic(u, np.interp(u, t, rate), frequency))
    b, d = values
    return {
        "observed": abs(actual),
        "baseline": abs(b),
        "driven": abs(d),
        "change": abs(d - b),
        "original_error": abs(b - actual),
        "driven_error": abs(d - actual),
    }
