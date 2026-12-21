"""Inspect passive and driven support after every 2 ms MuJoCo integration."""

import hashlib
import json
import sys
from pathlib import Path
from unittest.mock import patch

import mujoco as mj
import numpy as np
from m2_native_posture import floor_support
from m2_pair_model import jobs, pair, require, trial


def observe(a, variation, release_peak, scope="both", ankle="nominal"):
    m, d, s = [a.body.env[k] for k in "mds"]
    feet = [m.geom(k + "_sole_collision").id for k in ("left", "right")]
    weight = m.body_subtreemass[s.trunk] * abs(m.opt.gravity[2])
    original = mj.mj_step
    data = []
    probe = mj.MjData(m)
    force = np.zeros(6)
    loads = {}

    def record(model, state):
        original(model, state)
        if a.native.phase not in ("seated", "releasing", "settling"):
            return
        require(model is m and state is d, "wrong model")
        stamp = round(d.time * 1e6)
        mj.mj_copyData(probe, m, d)
        mj.mj_forward(m, probe)
        contacts, _ = floor_support(m, probe, s.floor, force, by_geom=loads)
        fraction = sum(loads.get(f, 0.0) for f in feet if f in contacts) / weight
        both = all(f in contacts for f in feet)
        data.append((stamp, float(fraction), both))

    joint = []
    normal = variation.observe_release

    def handoff(prefix):
        normal(prefix)
        # Identity at the last powered state, prior to changing any friction.
        v = np.empty(mj.mj_stateSize(m, mj.mjtState.mjSTATE_INTEGRATION))
        mj.mj_getState(m, d, v, mj.mjtState.mjSTATE_INTEGRATION)
        joint.append((hashlib.sha256(v.tobytes()).hexdigest(), bool(variation.engaged)))
        variation.peak = release_peak
        variation.select(scope, ankle)

    with (
        patch.object(mj, "mj_step", record),
        patch.object(variation, "observe_release", handoff),
    ):
        result = a.finish()
    times = {phase: i * 10000 for i, phase in result["changes"]}
    require("releasing" in times and data, "missing observation")
    edge = times["releasing"]
    require(
        [t for t, _, _ in data]
        == list(
            range(
                times["seated"] + 2000, times.get("fault", times.get("idle")) + 1, 2000
            )
        ),
        "incomplete substeps",
    )
    # Forward dynamics evaluated on a copy of the integrated state. Match every fifth
    # reading against the original, independently collected 100 Hz stream.
    for t, fraction, both in data[4::5]:
        w = a.body.observations[t // 10000]
        require(
            w["observed_us"] == t
            and abs(fraction - w["left_fraction"] - w["right_fraction"]) < 1e-10
            and both == (w["left_contact"] and w["right_contact"]),
            "force disagreement",
        )

    def describe(points):
        failures = [(t - edge, f, b) for t, f, b in points if not b or f < 0.90]
        return {
            "points": len(points),
            "below": len(failures),
            "first": failures[0] if failures else None,
            "min_fraction": min(f for t, f, b in points),
            "single": sum(not b for t, f, b in points),
        }

    from m2_release_transfer import OBS, UNIT, counts

    # Use the same feedback edge as in the archived traces. Solver step
    # timings above stay referenced to the earlier zero-drive decision.
    capture = a.body.feedback[edge // 10000 : edge // 10000 + 22]
    require(
        2 <= len(capture) <= 22
        and (
            len(capture) == 22
            or (
                "fault" in times
                and result["stop"].startswith("fault_")
                and times["fault"] == capture[-1]["sample_us"]
            )
        )
        and all(
            r["enabled"] is (i == 0) and r["sample_us"] == edge + 10000 * i
            for i, r in enumerate(capture)
        ),
        "capture edge",
    )
    pos = 2047 - np.array([counts(r["angles"], 1 / UNIT, 15) for r in capture])[:, OBS]
    ((fingerprint, engaged),) = joint
    return result, {
        "complete_200ms": len(capture) == 22,
        "start": pos[0].tolist(),
        "delta": (pos[1:] - pos[0]).tolist(),
        "state": fingerprint,
        "peak": release_peak,
        "engaged": engaged,
        "edge_us": edge,
        "before": describe([p for p in data if edge - 3000000 < p[0] <= edge]),
        "after": describe([p for p in data if p[0] > edge]),
        "seated": describe([p for p in data if p[0] <= edge]),
    }


def run(job):
    records = []
    for fixed in (False, True):
        a, b = [trial(job, fixed=fixed, fine=True, release_peak=p) for p in (12, 0)]
        for key in ("state", "edge_us", "seated", "before", "engaged"):
            require(a["fine"][key] == b["fine"][key], "changed before release")
        records.extend((a, b))
    return records


if __name__ == "__main__":
    from concurrent.futures import ProcessPoolExecutor

    batch = pair.windows(Path(sys.argv[1]))
    with ProcessPoolExecutor(max_workers=4) as pool:
        for records in pool.map(
            run, (j for j in jobs(batch, "sensitivity") if not j[-1])
        ):
            for r in records:
                print(json.dumps(r, allow_nan=False), flush=True)
