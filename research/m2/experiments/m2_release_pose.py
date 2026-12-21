"""Offline free release from the last powered pose. No fitted foot loads."""

from itertools import pairwise

import mujoco as mj
import numpy as np
from m2_dynamic import Start, velocity
from m2_fault_release_fit import initial
from m2_native_posture import MOTORS, POLICY_IDS, UNIT, floor_support
from m2_passive_fit import plant
from m2_release_axis import SplitPeak
from m2_settling import IDS, counts, require

ORDER = [IDS.index(i) for i in POLICY_IDS]


def prefix(rows):
    """Use only five consecutive powered frames, never future off observations."""
    require(tuple(MOTORS) == IDS and len(rows) == 5, "prefix length or order")
    require(all(r["enabled"] is True for r in rows), "unpowered prefix")
    require(all(b["seq"] == a["seq"] + 1 for a, b in pairwise(rows)), "gap")

    def clock(key):
        t = np.array([r[key] for r in rows], dtype=np.int64)
        return (t - t[-1]) / 1e6

    t, imu = clock("sample_us"), clock("imu_us")
    require(
        np.all((np.diff(t) > 0) & (np.diff(t) <= 0.020)) and np.all(np.diff(imu) >= 0),
        "clock",
    )
    raw = np.array([counts(r["angles"], 1 / UNIT, 15) for r in rows])
    q = raw[:, ORDER] * UNIT
    gyro = np.asarray([r["gyro_corrected"] for r in rows], float)
    g = np.asarray(rows[-1]["fused_gravity"], float)
    require(
        gyro.shape == (5, 3)
        and np.isfinite(gyro).all()
        and g.shape == (3,)
        and abs(np.linalg.norm(g) - 1) < 0.01,
        "imu",
    )
    require(
        np.all(gyro[1:][np.diff(imu) == 0] == gyro[:-1][np.diff(imu) == 0]),
        "repeated gyro",
    )
    return Start(t, q, g / np.linalg.norm(g), imu, gyro, {}), 2047 - raw


def simulate(
    rows,
    blend,
    *,
    method="slope",
    level=False,
    sole_gap=None,
    peak=9,
    scope="both",
    ankle="nominal",
    duration_ms=3000,
    original_solver=False,
):
    """Cross body roll with a symmetric translation of the collision soles.

    level changes body attitude. sole_gap independently selects the initial
    height difference after that rotation. Translations are fixed to the foot
    bodies throughout free motion. No forces hold either foot on the floor.
    """
    require(sole_gap in (None, "equal", "original"), "sole gap mode")
    start, raw = prefix(rows)
    require(len(blend) == 2 and all(0 <= v <= 1 for v in blend), "sole blend")
    env, m, d, s = plant(np.radians(start.q[-1]), start.g)
    require(
        type(duration_ms) is int
        and 100 <= duration_ms <= 3000
        and duration_ms % 10 == 0,
        "duration",
    )
    cal = SplitPeak(peak)
    cal.select(scope, ankle)
    cal.install(env)
    cal.observe_release(list(zip(raw, start.gyro, strict=True)))
    for side, w in zip(("left", "right"), blend, strict=True):
        g = m.geom(side + "_sole_collision")
        (vis,) = [
            m.geom(i)
            for i in range(m.ngeom)
            if m.geom_dataid[i] == g.dataid[0]
            and m.geom_bodyid[i] == g.bodyid[0]
            and not m.geom_contype[i]
            and not m.geom_conaffinity[i]
        ]
        require(np.dot(g.quat, vis.quat) > 0.9, "sole orientation")
        rot = (1 - w) * g.quat + w * vis.quat
        g.quat[:] = rot / np.linalg.norm(rot)
    mj.mj_setConst(m, d)
    if not original_solver:
        m.opt.cone = mj.mjtCone.mjCONE_ELLIPTIC
        m.opt.impratio = 100

    def place(roll):
        # Diagnostic counterfactual: rotate about the world X axis at
        # fixed encoder angles. No off-window measurements enter the solve.
        initial(env, start.g, start.q[-1])
        if roll:
            rot = np.array([np.cos(roll / 2), np.sin(roll / 2), 0.0, 0.0])
            q = d.qpos.copy()
            mj.mju_mulQuat(q[3:7], rot, d.qpos[3:7])
            d.qpos[:] = env["ground"](q)
            mj.mj_forward(m, d)
        # Height difference is independent of the common vertical placement.
        # It describes the installed collision meshes, not pressure or contact.
        heights = []
        for side in ("left", "right"):
            geom = m.geom(side + "_sole_collision")
            mesh = int(geom.dataid[0])
            require(mesh >= 0 and geom.type[0] == mj.mjtGeom.mjGEOM_MESH, "sole mesh")
            a = m.mesh_vertadr[mesh]
            xyz = m.mesh_vert[a : a + m.mesh_vertnum[mesh]]
            z = xyz @ d.geom_xmat[geom.id].reshape(3, 3)[2] + d.geom_xpos[geom.id, 2]
            heights.append(float(min(z) * 1000))
        return heights[0] - heights[1]

    roll = 0.0
    gap = original_gap = place(roll)
    if level:
        lo, hi = np.radians([-2.0, 2.0])
        left = place(lo)
        require(left * place(hi) < 0, "no level solution")
        for _ in range(24):
            mid = (lo + hi) / 2
            if left * place(mid) > 0:
                lo = mid
            else:
                hi = mid
        roll = (lo + hi) / 2
        gap = place(roll)
        require(abs(gap) < 1e-5, "sole height residual")
    shift = 0.0
    if sole_gap is not None:
        target = original_gap if sole_gap == "original" else 0.0
        shift = (target - gap) / 2
        before = d.qpos.copy()
        for side, dz in (("left", shift), ("right", -shift)):
            geom = m.geom(side + "_sole_collision")
            # Geom positions are body-local. Express the initial world Z
            # change in that frame, without rotating the contact surface.
            rotation = d.xmat[geom.bodyid[0]].reshape(3, 3)
            geom.pos[:] += rotation[2] * (dz / 1000)
        mj.mj_setConst(m, d)
        gap = place(roll)
        require(abs(gap - target) < 1e-5, "sole shift residual")
        require(np.allclose(before[3:], d.qpos[3:], rtol=0, atol=1e-10), "pose changed")
    distance = [
        mj.mj_geomDistance(m, d, s.floor, m.geom(side + "_sole_collision").id, 1, None)
        for side in ("left", "right")
    ]
    require(
        abs(1000 * (distance[0] - distance[1]) - gap) < 1e-4,
        "collision distance mismatch",
    )
    axes = env["axes"]
    d.qvel[3:6], d.qvel[axes] = velocity(start, method, 40)
    require(
        m.opt.timestep == 0.002
        and not d.ctrl.any()
        and not d.xfrc_applied.any()
        and not d.qfrc_applied.any(),
        "non-passive model",
    )
    samples = []
    feet = [m.geom(side + "_sole_collision").id for side in ("left", "right")]
    first_contact = [None, None]
    force = np.zeros(6)
    require(m.opt.integrator != mj.mjtIntegrator.mjINT_RK4, "multistage contact timing")
    steps = duration_ms // 2
    for step in range(steps + 1):
        if step % 5 == 0:
            samples.append(np.degrees(d.qpos[s.adr]).copy())
        if step < steps:
            m.dof_frictionloss[axes] = cal.friction(d.qvel[axes])
            mj.mj_step(m, d)
            # The single-step solver's contact buffer describes the start
            # of this integration step, not the next 10 ms encoder sample.
            if step < 50:
                loaded, _ = floor_support(m, d, s.floor, force)
                for i, foot in enumerate(feet):
                    if first_contact[i] is None and foot in loaded:
                        first_contact[i] = step * 2
    q = np.array(samples)
    require(
        not d.warning.number.any()
        and np.isfinite(q).all()
        and np.allclose(q[0], start.q[-1])
        and abs(d.time - duration_ms / 1000) < 1e-8,
        "invalid trajectory",
    )
    return {
        "ticks": np.rint((q[0] - q) / UNIT).astype(int),
        "quiet": bool(cal.engaged),
        "left_minus_right_mm": gap,
        "first_contact_ms": first_contact,
        "original_gap_mm": original_gap,
        "left_shift_mm": shift,
        "roll_deg": float(np.degrees(roll)),
        "hardware_clearance": False,
    }
