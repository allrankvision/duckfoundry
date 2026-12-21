"""Offline paired MuJoCo replay of the one-tick roll correction in yaw02.

The input goal is already the previous command in an echoed state. Replay
both histories from the same first enabled frame, without state correction.
"""

import io
import json
import math
import tarfile
from concurrent.futures import ProcessPoolExecutor
from itertools import groupby
from unittest.mock import patch

import m2_matched_commands as match
import mujoco as mj
import numpy as np
from m2_native_posture import MOTORS, POLICY_IDS, UNIT, floor_support
from m2_replay_profile import model_gains
from m2_settling import INDEX, ROOT, counts, read, require

ECHO = 8792
AXES = (1, 6)
ARCHIVE = ROOT.parent / "m2-goal-p1axes-20261220"
PINS = {
    0: "dc2fba1453c1f360f61228fb3931480349441efa99183e5f37b957ddd997cd9d",
    10: "cbcec90464218925a996d1154ca6a73abc2c337f6d43671f7dae6ef7dce801cf",
    20: "93e2c8b2d9f9d7e96e83c84da6491ed84dff7cb68971fb1271730a18c3f75375",
}
PROFILES = ("archive", "noslip10", "imp100")
STARTS = (*range(-10, 0, 2), *PINS)
MS = np.arange(-120, 302, 2)


def variant(rows, index):
    require(
        0 < index < len(rows) - 1 and tuple(MOTORS[j] for j in AXES) == (11, 21),
        "roll ids",
    )
    before, current, after = rows[index - 1 : index + 2]
    require(
        [r["seq"] for r in (before, current, after)] == [ECHO - 1, ECHO, ECHO + 1],
        "frame",
    )
    a, b, c = [
        np.array(counts(r["targets"], 1 / UNIT, 15)) for r in (before, current, after)
    ]
    require(
        np.array_equal(a, c)
        and tuple(np.flatnonzero(b - a)) == AXES
        and all(
            (a[j], b[j]) == pair
            for j, pair in zip(AXES, [(-69, -67), (57, 59)], strict=True)
        ),
        "unexpected pulse",
    )
    return (
        rows[:index] + [dict(current, targets=before["targets"][:])] + rows[index + 1 :]
    )


def inputs():
    pins = {
        p.split(ROOT.name + "/", 1)[1]: h
        for h, p in (
            line.split(maxsplit=1)
            for line in read(ROOT / "evidence.sha256", INDEX).decode().splitlines()
        )
        if ROOT.name + "/" in p
    }

    def load(name):
        return json.loads(read(ROOT / name, pins[name]))

    chains = load("binding.json")["chains"]
    require(chains == match.read(match.BANK)["chains"], "chain")
    with tarfile.open(ROOT / "yaw02/bench-files.tar.gz") as t:
        header = t.extractfile("sketch/measured_seat_session.h").read()
    gain = model_gains("yaw02", header, POLICY_IDS)
    groups = [
        list(g)
        for enabled, g in groupby(
            load("yaw02/trace.json")["rows"], lambda r: r["enabled"]
        )
        if enabled
    ]
    rows = groups[1]
    index = ECHO - rows[0]["seq"]
    rows = rows[: index + 32]
    require(
        len(groups) == 3 and rows[0]["seq"] == 6831 and rows[-1]["seq"] == ECHO + 31,
        "coverage",
    )
    for i, r in enumerate(rows):
        require(
            r["mask"] == 32767
            and r["imu_ok"]
            and not r["watchdog"]
            and not any(r["servo_errors"])
            and r["epoch"] == rows[0]["epoch"]
            and r["seq"] == 6831 + i
            and np.isfinite(
                r["targets"] + r["angles"] + r["gyro_corrected"] + r["fused_gravity"]
            ).all(),
            "state",
        )
        if i:
            for field in ("sample_us", "imu_us"):
                require(0 < r[field] - rows[i - 1][field] <= 20000, "sample timing")
        if i >= index - 13:
            require(
                r["posture_status"] == 258
                and 0 <= r["sample_us"] - r["imu_us"] <= 20000,
                "hold",
            )
    return rows, chains, gain, index


def record(rows, chains, gain, index, lag, profile, *, pulse=None):
    samples = []

    class Observe(match.Variation):
        def install(self, env):
            super().install(env)
            m, d, s = env["m"], env["d"], env["s"]
            require(profile in PROFILES and lag in PINS, "scenario")
            if profile == "noslip10":
                m.opt.noslip_iterations = 10
            if profile == "imp100":
                m.opt.cone = mj.mjtCone.mjCONE_ELLIPTIC
                m.opt.impratio = 100
            feet = [m.geom(name + "_sole_collision").id for name in ("left", "right")]
            axes = [s.adr[POLICY_IDS.index(MOTORS[i])] for i in AXES]
            for j, side in zip(axes, ("left", "right"), strict=True):
                require(m.joint(side + "_hip_roll").qposadr[0] == j, "joint order")
            head = m.geom("head_collision").bodyid[0]
            require(
                set(feet) == s.feet
                and m.body(s.trunk).name == "trunk_base"
                and head == m.joint("head_roll").bodyid[0]
                and m.site("imu").bodyid[0] == s.trunk
                and np.array_equal(m.site("imu").quat, [1, 0, 0, 0]),
                "geometry",
            )
            weight = sum(m.body_mass) * (-m.opt.gravity[2])
            force = np.empty(6)
            scratch = mj.MjData(m)
            act = env["apply"]
            act.__globals__["gain"] = gain

            def apply(goal):
                ms = round(d.time * 1000) - index * 10
                if pulse is not None and pulse[0] <= ms < pulse[0] + 10:
                    goal = goal.copy()
                    for i, v in zip(AXES, pulse[1], strict=True):
                        goal[POLICY_IDS.index(MOTORS[i])] = v
                act(goal)
                if not MS[0] <= ms <= MS[-1]:
                    return
                require(ms == MS[len(samples)], "clock")
                # Step uses the newly set input. Compute the forces on a copy
                # to avoid stale contacts or perturbing the live warm start.
                mj.mj_copyData(scratch, m, d)
                mj.mj_forward(m, scratch)
                load = {}
                contacts, _ = floor_support(m, scratch, s.floor, force, by_geom=load)
                support = [load.get(i, 0) / weight for i in feet]
                trunk = scratch.xmat[s.trunk].reshape(3, 3)
                face = scratch.xmat[head].reshape(3, 3)
                require(not scratch.warning.number.any(), "solver")
                samples.append(
                    np.concatenate(
                        (
                            np.degrees(scratch.sensor("imu_ang_vel").data),
                            np.degrees(d.qpos[axes]) / UNIT,
                            support,
                            [int(contacts == s.feet)],
                            trunk.flatten(),
                            face.flatten(),
                            (trunk.T @ face).flatten(),
                            goal,
                        )
                    )
                )

            env["apply"] = apply

    with patch.object(match, "Variation", Observe):
        predicted = match.predict(rows, chains, lag)
    require(len(samples) == len(MS) and np.isfinite(samples).all(), "sample span")
    return np.array(samples), predicted


def separation(a, b):
    """Geodesic angle between orientation matrices in degrees."""
    relative = np.swapaxes(a, -2, -1) @ b
    skew = relative - np.swapaxes(relative, -2, -1)
    return np.degrees(
        np.arctan2(
            np.linalg.norm(skew, axis=(-2, -1)) / math.sqrt(2),
            np.trace(relative, axis1=-2, axis2=-1) - 1,
        )
    )


def support(x):
    feet = x[:, 5:7]
    both = feet.sum(axis=1)
    return {
        "min_sum": float(min(both)),
        "min_single": float(feet.min()),
        "unsupported_ms": 2 * int(np.count_nonzero((x[:, 7] != 1) | (both < 0.9))),
    }


def pair(a, b, lag):
    require(
        lag in STARTS
        and a.shape == b.shape == (len(MS), 49)
        and np.isfinite(a).all()
        and np.isfinite(b).all(),
        "matrix",
    )
    mask = (MS >= lag) & (MS < lag + 10)
    delta = (a[:, 35:] - b[:, 35:]) * (180 / np.pi) / UNIT
    expected = np.zeros_like(delta)
    for i in AXES:
        expected[mask, POLICY_IDS.index(MOTORS[i])] = 2
    require(
        np.array_equal(np.rint(delta), expected)
        and not np.any(delta[expected == 0])
        and np.max(np.abs(delta - expected)) < 1e-5,
        "not isolated",
    )
    require(
        np.array_equal(a[MS < lag], b[MS < lag])
        and np.array_equal(a[MS == lag, :5], b[MS == lag, :5]),
        "different history",
    )
    results = []
    for stop in (100, 300):
        x, y = a[(MS >= -10) & (MS < stop - 10)], b[(MS >= -10) & (MS < stop - 10)]
        diff = x - y
        turns = [
            float(
                max(
                    separation(
                        x[:, j : j + 9].reshape(-1, 3, 3),
                        y[:, j : j + 9].reshape(-1, 3, 3),
                    )
                )
            )
            for j in [8, 17, 26]
        ]
        results.append(
            {
                "ms": stop,
                "trunk_deg": turns[0],
                "head_deg": turns[1],
                "relative_deg": turns[2],
                "peak_rate_diff_dps": float(np.linalg.norm(diff[:, :3], axis=1).max()),
                "peak_roll_ticks": float(abs(diff[:, 3:5]).max()),
                "peak_load_diff": float(abs(diff[:, 5:7]).max()),
                "original": support(x),
                "removed": support(y),
            }
        )
    return results


def compare_device(rows, index, x, y):
    # Use the same sample as origin, no fitted time shift. Read completion
    # is not the physical time of conversion. Compare at nearest 2 ms tick.
    ref = rows[index - 1]["sample_us"]
    nearby = rows[index - 11 : index + 12]
    imu_ms = np.array([r["imu_us"] - ref for r in nearby]) / 1000
    sample_ms = np.array([r["sample_us"] - ref for r in nearby]) / 1000
    obs = np.array([r["gyro_corrected"] for r in nearby])
    enc = np.array([counts(r["angles"], 1 / UNIT, 15) for r in nearby])[:, AXES]
    results = []
    for start in (-100, 0):
        ids = np.flatnonzero((imu_ms >= start) & (imu_ms < start + 100))
        ticks = np.flatnonzero((sample_ms >= start) & (sample_ms < start + 100))
        require(9 <= len(ids) <= 11 and 9 <= len(ticks) <= 11, "window")
        selected = np.argmin(abs(MS[:, None] + 10 - imu_ms[ids]), axis=0)
        joint = np.argmin(abs(MS[:, None] + 10 - sample_ms[ticks]), axis=0)
        require(
            max(abs(MS[selected] + 10 - imu_ms[ids])) <= 1
            and max(abs(MS[joint] + 10 - sample_ms[ticks])) <= 1,
            "alignment",
        )
        a, b = x[selected, :3], y[selected, :3]
        physical = obs[ids]

        def peak(v):
            return float(np.linalg.norm(v, axis=1).max())

        results.append(
            {
                "start_ms": start,
                "n": len(ids),
                "measured_peak": peak(physical),
                "model_peak": peak(a),
                "removed_peak": peak(b),
                "max_error": peak(a - physical),
                "max_change": peak(a - b),
                "rms_error": float(
                    np.sqrt(np.mean(np.sum((a - physical) ** 2, axis=1)))
                ),
                "rms_change": float(np.sqrt(np.mean(np.sum((a - b) ** 2, axis=1)))),
                "measured_span_ticks": np.ptp(enc[ticks], axis=0).tolist(),
                "model_span_ticks": np.ptp(np.rint(x[joint, 3:5]), axis=0).tolist(),
                "roll_bias_ticks": (x[joint, 3:5] - enc[ticks]).mean(axis=0).tolist(),
            }
        )
    return results


def job(key):
    onset, profile = key
    lag = max(0, onset)
    require(onset in STARTS and profile in PROFILES, "case")
    rows, chains, gain, index = inputs()
    alternative = variant(rows, index)
    if onset < 0:
        # Only advance the known pulse. Do not reveal future targets.
        pulse = (onset, np.radians(np.array(rows[index]["targets"])[list(AXES)]))
        x, predicted = record(
            alternative, chains, gain, index, lag, profile, pulse=pulse
        )
    else:
        x, predicted = record(rows, chains, gain, index, lag, profile)
    if profile == "archive" and onset >= 0:
        ref = read(ARCHIVE / f"archive-yaw02-1-{lag}.npz", PINS[lag])
        with np.load(io.BytesIO(ref), allow_pickle=False) as expected:
            for name, current in zip(("g", "q"), zip(*predicted), strict=True):
                require(
                    np.array_equal(current, expected[name][: len(rows)]), "prior model"
                )
    y, _ = record(alternative, chains, gain, index, lag, profile)
    return {
        "lag": lag,
        "onset_ms_from_decision": onset + 10,
        "profile": profile,
        "paired": pair(x, y, onset),
        "device": compare_device(rows, index, x, y),
        "samples": [x[:, :35].tolist(), y[:, :35].tolist()],
    }


if __name__ == "__main__":
    with ProcessPoolExecutor(max_workers=4) as pool:
        print(
            json.dumps(
                list(pool.map(job, [(lag, p) for lag in STARTS for p in PROFILES])),
                indent=2,
                allow_nan=False,
            )
        )
