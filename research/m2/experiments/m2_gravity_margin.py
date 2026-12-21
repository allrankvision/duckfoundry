"""Historical sensitivity at fixed joint readings, never a motion permit."""

import json

import numpy as np
from m2_settling import INDEX, NAMES, ROOT, read, require


def unit(x):
    x = np.asarray(x, dtype=float)
    n = np.linalg.norm(x, axis=-1, keepdims=True)
    require(
        x.shape[-1:] == (3,) and np.all(np.isfinite(n)) and np.all(n > 1e-9),
        "bad vector",
    )
    return x / n


def dot(a, b):
    return np.sum(a * b, axis=-1)


def angle(a, b):
    return np.degrees(np.arccos(np.clip(dot(unit(a), unit(b)), -1, 1)))


def geometry(chains, q):
    """Columns of each transformation express ankle axes in trunk coordinates."""
    require(q.ndim == 2 and q.shape[1] == 15 and np.all(np.isfinite(q)), "joint array")
    require(
        [[row[0] for row in c] for c in chains]
        == [list(range(i, i + 5)) + [None] for i in (0, 5)],
        "leg axes",
    )
    for chain in chains:
        m = np.broadcast_to(np.eye(3), (len(q), 3, 3))
        p = np.zeros((len(q), 3))
        for j, offset, basis in chain:
            p += m @ np.array(offset)
            m = m @ np.array(basis).T
            if j is not None:
                u = np.radians(q[:, j])
                c, s = np.cos(u)[:, None], np.sin(u)[:, None]
                x, y = m[:, :, 0].copy(), m[:, :, 1].copy()
                m[:, :, 0], m[:, :, 1] = c * x + s * y, c * y - s * x
        normal = unit(m @ unit([0.999, 0.045, 0]))
        yield normal, 1000 * p + 3.07 * normal


def margins(g, left, right, delta):
    """Signed angular distances to each 6 degree cap and the 4 mm gap band."""
    g = unit(g)
    d = np.linalg.norm(delta, axis=-1)
    require(np.all(np.isfinite(d)), "bad separation")
    # If the separation is <=4 mm, no unit gravity direction can exceed 4 mm.
    scale = np.maximum(d, 4.0)
    gap = np.degrees(
        np.arcsin(4 / scale) - np.arcsin(np.minimum(1, abs(dot(delta, g)) / scale))
    )
    return np.stack(
        [6 - angle(g, left), 6 - angle(g, right), np.where(d <= 4, 180.0, gap)], axis=-1
    )


def pitch(g, degrees):
    """Change atan2(g.x,-g.z) while keeping the lateral component fixed."""
    c, s = np.cos(np.radians(degrees)), np.sin(np.radians(degrees))
    x, y, z = np.moveaxis(g, -1, 0)
    return np.stack([c * x - s * z, y, c * z + s * x], axis=-1)


def evaluate(name, rows, cal, chains):
    def col(key):
        return np.asarray([r[key] for r in rows])

    status = col("posture_status")
    seq = col("seq")
    it = col("imu_us")
    require(
        np.all(np.diff(seq) == 1) and np.all(np.diff(it) > 0) and col("imu_ok").all(),
        "trace gap",
    )
    w = col("gyro_corrected")
    require(
        cal["calibrated"]
        and cal["method"] == "offset"
        and np.allclose(w, col("imu_gyro_dps") - cal["gyro_zero_dps"], atol=1e-5),
        "calibration",
    )
    a = col("imu_acc_ms2") + cal["acc_offset_ms2"]
    g = unit(col("fused_gravity"))
    q = col("angles")
    (l, h), (r, j) = geometry(chains, q)
    delta = h - j
    idx = np.flatnonzero(status == 258)
    require(len(idx) > 0, "no hold")
    for ii in np.split(idx, np.flatnonzero(np.diff(idx) > 1) + 1):
        windows = []
        for start in range(0, len(ii) - 99, 100):
            s = ii[start : start + 100]
            if (
                np.max(np.linalg.norm(w[s], axis=1)) > 2
                or np.ptp(q[s, :10], axis=0).max() > 0.18
            ):
                continue
            require(
                all(
                    rows[i]["enabled"]
                    and rows[i]["mask"] == 32767
                    and rows[i]["servo_errors"] == [0] * 15
                    for i in s
                ),
                "health",
            )
            accel = a[s].mean(0)
            fused = unit(g[s].mean(0))
            direction = unit(accel)
            original = margins(g[s], l[s], r[s], delta[s])
            fixed = margins(direction, l[s], r[s], delta[s])
            windows.append(
                {
                    "seq": int(seq[s[0]]),
                    "span_us": int(it[s[-1]] - it[s[0]]),
                    "accel_norm": float(np.linalg.norm(accel)),
                    "diff_deg": float(angle(direction, fused)),
                    "min_deg": original.min(0).tolist(),
                    "acc_min_deg": fixed.min(0).tolist(),
                    "shifted": {
                        str(d): int(
                            (
                                margins(pitch(g[s], d), l[s], r[s], delta[s]).min(1) < 0
                            ).sum()
                        )
                        for d in [-1.0, -0.5, -0.25, 0.0, 0.25, 0.5, 1.0]
                    },
                    "separation_deg": float(np.max(angle(l[s], r[s]))),
                    "vulnerable_at_025": int((original.min(1) < 0.25).sum()),
                }
            )
        yield {"name": name, "first": int(seq[ii[0]]), "windows": windows}


def run():
    pins = {
        p.split(ROOT.name + "/", 1)[1]: h
        for h, p in (
            x.split(maxsplit=1)
            for x in read(ROOT / "evidence.sha256", INDEX).decode().splitlines()
        )
        if ROOT.name + "/" in p
    }

    def load(p):
        return json.loads(read(ROOT / p, pins[p]))

    chains = load("binding.json")["chains"]
    result = []
    for name in NAMES:
        cal = load(name + "/pre.json")["end"]["raw"]["imu_calibration"]
        rows = load(name + "/trace.json")["rows"]
        result.extend(evaluate(name, rows, cal, chains))
    return {
        "source": "historical_fixed_encoder",
        "hardware_clearance": False,
        "holds": result,
    }


if __name__ == "__main__":
    print(json.dumps(run(), allow_nan=False))
