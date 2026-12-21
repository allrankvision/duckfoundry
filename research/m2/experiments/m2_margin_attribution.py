"""Offline margin diagnostics for aligned historical and simulated feedback."""

import math

import numpy as np
from m2_gravity_margin import angle, geometry, margins, unit


def projection(chains, g, q):
    """Left, right and foot-height-gap angular margins, in degrees."""
    if g.shape != (len(q), 3) or len(q) == 0:
        raise ValueError("unpaired gravity")
    (l, h), (r, j) = geometry(chains, q)
    return margins(g, l, r, h - j)


def split_inputs(chains, gd, qd, gm, qm):
    """Symmetric contributions to model minus recorded margins at each frame."""
    if qd.shape != qm.shape:
        raise ValueError("unpaired joints")
    a = projection(chains, gd, qd)
    b = projection(chains, gm, qm)
    c = projection(chains, gm, qd)
    d = projection(chains, gd, qm)
    return a, b, ((b - d) + (c - a)) / 2, ((b - c) + (d - a)) / 2


def leg_terms(chains, gd, qd, gm, qm, side):
    """Average over every order of replacing five leg joints and gravity.

    Signs are model minus recording. These are effects of replacing inputs
    to geometry, not an estimate of forces or causes of the discrepancies.
    """
    if (
        side not in (0, 1)
        or qd.shape != qm.shape
        or len(qd) == 0
        or gd.shape != gm.shape
        or gd.shape != (len(qd), 3)
    ):
        raise ValueError("invalid aligned data")
    values = []
    for mask in range(32):
        q = np.array(qm, dtype=float, copy=True)
        for j in range(5):
            if mask & (1 << j):
                i = 5 * side + j
                q[:, i] = qd[:, i]
        normal = list(geometry(chains, q))[side][0]
        values.append((6 - angle(gm, normal), 6 - angle(gd, normal)))

    def at(m):
        return values[m & 31][m >> 5]

    parts = np.zeros((len(gd), 6))
    for m in range(64):
        for j in range(6):
            if not m & (1 << j):
                parts[:, j] += (at(m) - at(m | (1 << j))) / (
                    6 * math.comb(5, m.bit_count())
                )
    return parts


def transfer_offset(gd, qd, gm, qm):
    """Fit once, with gravity decomposed into two signed projected angles."""
    if (
        qd.shape != qm.shape
        or qd.shape != (len(gd), 15)
        or gd.shape != gm.shape
        or not len(gd)
    ):
        raise ValueError("unpaired fit")
    if not np.isfinite(qd).all() or not np.isfinite(qm).all():
        raise ValueError("invalid encoder")
    return (_pose(gd) - _pose(gm)).mean(0), (qd - qm)[:, :10].mean(0)


def _pose(g):
    if (
        g.ndim != 2
        or g.shape[1] != 3
        or not np.isfinite(g).all()
        or np.any(g[:, 2] >= 0)
    ):
        raise ValueError("expected downward gravity")
    return np.arctan2(g[:, :2], -g[:, 2:])


def adjusted(g, q, offset):
    """Predicted observations only. Never apply to commands or calibration."""
    dp, dq = offset
    if (
        q.shape != (len(g), 15)
        or dp.shape != (2,)
        or dq.shape != (10,)
        or not np.isfinite(dq).all()
    ):
        raise ValueError("invalid offset or observation")
    p = _pose(g) + dp
    if not np.all(np.abs(p) < np.pi / 2):
        raise ValueError("outside downward hemisphere")
    out = np.array(q, dtype=float, copy=True)
    out[:, :10] += dq
    return unit(np.c_[np.tan(p), -np.ones(len(g))]), out
