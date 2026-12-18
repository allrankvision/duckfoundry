"""Passive M2 rollout, sensitivity parameters and 700 ms scoring.

Offline only. Requires a configured MuJoCo engine, a time-aligned trial
and matching proc/imu filter modules supplied by the model adapter. No
deployment imports, model files or data capture are performed here.
"""

from dataclasses import dataclass, replace

import mujoco as mj
import numpy as np
from m2_release_observer import POLICY_IDS, fuse, velocity

HIPS = [POLICY_IDS.index(i) for i in (12, 13, 22, 23)]
PITCH = POLICY_IDS.index(31)
ANKLES = [POLICY_IDS.index(i) for i in (14, 24)]


@dataclass(frozen=True)
class Model:
    pitch_deg: float = 0
    jaw_mm: float = 0
    neck_peak: float = 4
    hip_peak: float = 2
    width_dps: float = 40
    contact_s: float = 0.035
    legacy_leg: bool = False
    cold_only: bool = False
    cold_hip: float = 16
    cold_head: float = 2
    ankle_extra: float = 0
    ankle_width: float = 40
    warm_ankle: float = 8
    warm_neck: float = 2
    warm_knee: float = 1
    warm_hip: float = 1


@dataclass(frozen=True)
class Params:
    hip_inertia: float = 1
    knee_inertia: float = 1
    neck_inertia: float = 1
    ankle_inertia: float = 1
    damping: float = 1
    hip: float = 1
    knee: float = 1
    ankle: float = 2
    neck: float = 2
    width: float = 40
    leg_extra: float = 1
    neck_extra: float = 0
    method: str = "slope"
    ms: int = 40


class Sensitivity:
    """Apply one parameter set relative to the same engine baseline each time."""

    def __init__(self, engine, original):
        self.engine = e = engine
        self.original = original
        self.arm = e.m.dof_armature[e.axes].copy()
        self.damping = e.m.dof_damping[e.axes].copy()

    def apply(self, p):
        e = self.engine
        scale = np.ones(len(e.axes))
        scale[HIPS[::2]] = p.hip_inertia
        scale[HIPS[1::2]] = p.knee_inertia
        scale[ANKLES] = p.ankle_inertia
        scale[5:9] = p.neck_inertia
        e.m.dof_armature[e.axes] = self.arm * scale
        e.m.dof_damping[e.axes] = self.damping * p.damping
        return replace(
            self.original,
            warm_hip=p.hip,
            warm_knee=p.knee,
            warm_neck=p.neck,
            warm_ankle=p.ankle,
            ankle_extra=8 - p.ankle,
            ankle_width=p.width,
            hip_peak=1 + p.leg_extra,
            cold_only=False,
            neck_peak=4 + p.neck_extra,
        )


def initial(env, gravity, angles):
    m, d, s = (env[k] for k in ("m", "d", "s"))
    mj.mj_resetData(m, d)
    pos = m.key("STAND").qpos.copy()
    pos[s.adr] = np.radians(angles)
    # A horizontal plane does not constrain yaw.
    quat = np.r_[1 - gravity[2], -gravity[1], gravity[0], 0.0]
    if np.linalg.norm(quat) < 1e-6:
        raise ValueError("Inverted start")
    pos[3:7] = quat / np.linalg.norm(quat)
    d.qpos[:] = env["ground"](pos)
    mj.mj_forward(m, d)
    if not np.allclose(-d.xmat[s.trunk, 6:9], gravity, atol=1e-6):
        raise ValueError("Gravity mismatch")
    return d.qpos.copy()


def factors(params):
    hip, knee, ankle, neck = params
    return np.array(
        [
            neck if i >= 30 else {2: hip, 3: knee, 4: ankle}.get(i % 10, 16.0)
            for i in POLICY_IDS
        ]
    )


def angle(dot):
    return np.degrees(np.arccos(np.clip(dot, -1, 1)))


def rms(v):
    return float(np.sqrt(np.mean(np.square(v))))


def tilt(t, g):
    x = angle(-g[:, 2])
    cross = np.flatnonzero(x > 12)
    return {
        "peak_deg": float(max(x)),
        "over12_ms": float(t[cross[0]] * 1000) if len(cross) else None,
    }


def translation(engine):
    """Least squares root velocity if the nearby sole contact points do not slip."""
    m, d, s = engine.m, engine.d, engine.s
    values = []
    for i in sorted(s.feet):
        segment = np.empty(6)
        distance = mj.mj_geomDistance(m, d, s.floor, i, 0.1, segment)
        if distance > 0.003:
            continue
        jac = np.zeros((3, m.nv))
        mj.mj_jac(m, d, jac, None, segment[3:], m.geom_bodyid[i])
        values.append(-jac[:, 3:] @ d.qvel[3:])
    return np.mean(values, axis=0) if values else np.zeros(3)


@dataclass(frozen=True)
class Motion:
    q: np.ndarray
    g: np.ndarray
    acc: np.ndarray
    gyro: np.ndarray
    v: np.ndarray
    dt: float


def simulate(engine, start, p, method, ms=40, duration=0.72):
    """Version-1 release law plus a causal initial velocity and native IMU site."""
    engine.configure(p)
    m, d, s = engine.m, engine.d, engine.s
    axes = engine.axes
    m.dof_solimp[axes] = engine.imp
    m.dof_frictionloss[axes] = engine.base * factors((1, 1, p.warm_ankle, 2))
    initial(engine.env, start.g, start.q[-1])
    omega, speed = velocity(start, method, ms)
    d.qvel[3:6] = omega
    d.qvel[axes] = speed
    if method in ("feet", "robust", "drift"):
        d.qvel[:3] = translation(engine)
    v = d.qvel.copy()
    if method == "drift":
        # Advance the orientation from the IMU clock to the encoder anchor.
        mj.mju_quatIntegrate(d.qpos[3:7], omega, -start.imu[-1])
        d.qpos[:] = engine.env["ground"](d.qpos.copy())
    if d.ctrl.any() or d.xfrc_applied.any() or d.qfrc_applied.any():
        raise ValueError("Expected passive dynamics")
    variable = axes[HIPS + [PITCH] + ANKLES]
    base = np.array([p.warm_hip, p.warm_knee] * 2 + [p.warm_neck] + [p.warm_ankle] * 2)
    extra = np.array(
        [p.hip_peak - 1] * 4
        + [0 if p.cold_only else p.neck_peak - 4]
        + [p.ankle_extra] * 2
    )
    width = np.radians([p.width_dps] * 5 + [p.ankle_width] * 2)
    dt = m.opt.timestep
    n = int(np.ceil(duration / dt)) + 1
    q = np.empty((n, len(axes)))
    g, acc, gyro = np.empty((3, n, 3))
    if m.site("imu").bodyid[0] != s.trunk or not np.allclose(
        m.site("imu").quat, [1, 0, 0, 0]
    ):
        raise ValueError("Unexpected IMU frame")
    for i in range(n):
        q[i] = np.degrees(d.qpos[s.adr])
        m.dof_frictionloss[variable] = engine.base * (
            base + extra * np.exp(-((d.qvel[variable] / width) ** 2))
        )
        # mj_step exposes pre-integration kinematics and sensor samples.
        mj.mj_step(m, d)
        g[i] = -d.xmat[s.trunk, 6:9]
        acc[i] = -d.sensor("imu_accel").data
        gyro[i] = np.degrees(d.sensor("imu_ang_vel").data)
    if (
        d.warning.number.any()
        or abs(d.time - n * dt) > 1e-7
        or not all(np.isfinite(x).all() for x in (q, g, acc, gyro))
    ):
        raise ValueError("Invalid simulation")
    return Motion(q, g, acc, gyro, v, dt)


def sensors(trial):
    it = trial.w.imu_time
    valid = (it > 0) & (it <= 0.7) & np.r_[False, np.diff(it) > 1e-7]
    return it[valid], trial.w.gravity[valid], trial.gyro[valid]


def interpolate(a, t, dt):
    return np.stack([np.interp(t, np.arange(len(x)) * dt, x) for x in a.T], axis=1)


def score(trial, motion, *, proc, imu, details=False):
    t, truth, measured_gyro = sensors(trial)
    w = trial.w
    gy = interpolate(motion.gyro, t, motion.dt)
    ac = interpolate(motion.acc, t, motion.dt)
    raw = motion.g[np.rint(t / motion.dt).astype(int)]
    fused = fuse(trial.start, t, ac, gy, proc=proc, imu=imu)
    use = (w.t > 0) & (w.t <= 0.7)
    dq = motion.q[np.rint(w.t[use] / motion.dt).astype(int)] - w.q[use]

    def compare(g):
        return dict(
            **tilt(t, g),
            rmse=rms(angle(np.sum(g * truth, axis=1))),
            end_deg=float(angle(-g[-1, 2])),
        )

    result = {
        "raw": compare(raw),
        "fused": compare(fused),
        "measured": tilt(t, truth),
        "gyro_dps": rms(gy - measured_gyro),
        "joint_deg": rms(dq),
        "v": motion.v.tolist(),
    }
    if details:
        result.update(
            t=t.tolist(),
            ref_g=truth.tolist(),
            pred_g=fused.tolist(),
            body_g=raw.tolist(),
            sim_gyro=gy.tolist(),
            real_gyro=measured_gyro.tolist(),
            sim_acc=ac.tolist(),
            joint_ms=(w.t[use] * 1000).tolist(),
            joint_error_deg=dq.tolist(),
            gyro_only_check=compare(
                fuse(
                    trial.start, t, np.zeros_like(ac), measured_gyro, proc=proc, imu=imu
                )
            ),
        )
    return result
