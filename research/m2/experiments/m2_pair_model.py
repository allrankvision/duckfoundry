"""Project uptake ages onto a 100 Hz simulated stand. No physical interface."""

import ctypes as ct
import hashlib
import importlib.util
import json
import os
import sys
import tempfile
from functools import lru_cache
from pathlib import Path
from unittest.mock import patch

import m2_pair_exit as pair
import numpy as np
from m2_host_timing import require
from m2_release_axis import SplitPeak

FIELDS = (
    "ticks",
    "trip",
    "joins",
    "decision",
    "later",
    "release",
    "verified",
    "cause",
    "hard",
    "at",
    "age",
)
FW = Path(os.environ["M2_SUPERVISOR_FW"])
SEEDS = ("diag01", "diag02", "yaw01", "yaw02")


def pinned(name, digest):
    path = FW.parent / name
    data = path.read_bytes()
    require(hashlib.sha256(data).hexdigest() == digest, name)
    return data


def module(name, digest):
    data = pinned(name + ".py", digest)
    path = FW.parent / (name + ".py")
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    exec(compile(data, str(path), "exec"), mod.__dict__)  # noqa: S102 - pinned controller source
    return mod


@lru_cache
def library():
    sim = module(
        "m2_model_session",
        "f2f5334d0ed42680dad359b2845f9980a1719bedfdc64d93d8bab965ecea380b",
    )
    exit_model = module(
        "m2_exit_model",
        "3dd764fb27de0c55394a61fbefd379bfe4d070381c781a7e95c7d5575bae2724",
    )
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        pair.tail.copy_headers(work, FW)
        # The gate-only suite uses placeholders. Only the model-specific
        # calibrated geometry and trajectory are valid for a dynamics trial.
        for folder, name, digest in (
            (
                sim.DATA,
                "m2_local_data.h",
                "f3d6fa501d9904a40ae76fc569213a3a7db3028337402a7b409983553e05b933",
            ),
            (
                sim.MOTION,
                "m2_local_skill.h",
                "0ea87f07b2ce157e244909841f7ace5921b071ca770649dfbde7e6be40153061",
            ),
        ):
            data = (folder / name).read_bytes()
            require(hashlib.sha256(data).hexdigest() == digest, name)
            (work / name).write_bytes(data)
        (work / "m2_model_session.cpp").write_bytes(
            pinned(
                "m2_model_session.cpp",
                "c927e39e393615196a0dd7b17b6b701e086b142b0cb0f7a0f37178f339463807",
            )
        )
        source = work / "model.cpp"
        source.write_bytes(
            b"#define M2_OFFLINE_REPLAY\n"
            + Path(__file__).with_suffix(".cpp").read_bytes()
        )
        lib = sim.build(source)
    lib.configure.argtypes = [
        ct.c_void_p,
        ct.c_uint * 64,
        ct.c_uint,
        ct.c_bool,
        ct.c_bool,
    ]
    lib.configure.restype = None
    lib.audit.argtypes = [ct.c_void_p, ct.c_uint * len(FIELDS)]
    lib.audit.restype = None
    return sim, exit_model, lib


def trial(
    job, *, fixed=False, fine=False, release_peak=12, scope="both", ankle="nominal"
):
    name, rows, expected, seed, delay, timer = job
    sim, model, lib = library()
    ages = [check - source if seq else 0xFFFFFFFF for _, _, check, seq, source in rows]
    raw = sim.read(sim.ROOT / "runs/m2-controller-20261218-onsite" / seed / "pre.json")[
        "end"
    ]["raw"]
    require(release_peak in (0, 12), "invalid low-speed peak")
    variation = SplitPeak(12)
    with patch.object(sim, "cases", return_value={seed: raw}):
        a = sim.Model(
            lib,
            seed,
            cycles=1,
            delay=0,
            variation=variation,
        )
    lib.configure(a.native.handle, (ct.c_uint * 64)(*ages), delay, timer, fixed)
    a.body.env["apply"].__globals__["gain"] = np.array(
        [
            5 if i == 32 else 21 if i in (12, 14, 22, 24) else 24
            for i in model.POLICY_IDS
        ]
    )
    if fine:
        from m2_pair_support import observe

        result, detail = observe(a, variation, release_peak, scope, ankle)
    else:
        result = a.finish()
        detail = None
    audit = (ct.c_uint * len(FIELDS))()
    lib.audit(a.native.handle, audit)
    record = dict(zip(FIELDS, audit, strict=True))
    tail = model.seat_witness(a.body.feedback, a.body.observations, result["name"])
    from m2_exit_witness import supported

    final = a.body.feedback[-1]
    support = supported(
        a.body.feedback,
        a.body.observations,
        result["name"],
        final["seq"],
        final["ns"],
        model.seat_witness,
    )
    if detail and not detail["complete_200ms"]:
        require(
            not support and not record["verified"] and not a.native.completed,
            "early exit credited",
        )
    require(not support or not tail["off_violations"], "inconsistent witness")
    return dict(
        path=name,
        fixed=fixed,
        fine=detail,
        supported=support,
        seed=seed,
        delay_us=delay,
        timer=timer,
        expected=expected,
        hardware_clearance=False,
        completed=a.native.completed,
        **record,
        tail=tail,
        **{
            k: result[k]
            for k in (
                "stop",
                "single_model_pass",
                "changes",
                "down_min_load",
                "off_min_load",
                "down_peak_m_s",
                "rejected",
            )
        },
    )


def jobs(batch, panel):
    if panel == "all":
        for name, (rows, first) in batch.items():
            yield name, rows, first, SEEDS[0], 1500000, False
    else:
        require(panel == "sensitivity", "invalid panel")
        for name in (
            "even65/1-original/1000000-baseline",
            "even65/1-original/1000000-down",
            "odd65/1-original/1000000-down",
        ):
            rows, first = batch[name]
            for seed in SEEDS:
                for delay in [0, 1500000, 5000000] if first else [1500000]:
                    for timer in [False, True] if first else [False]:
                        yield name, rows, first, seed, delay, timer


if __name__ == "__main__":
    from concurrent.futures import ProcessPoolExecutor

    batch = pair.windows(Path(sys.argv[1]))
    with ProcessPoolExecutor(max_workers=4) as pool:
        for result in pool.map(trial, jobs(batch, sys.argv[2])):
            print(json.dumps(result, allow_nan=False), flush=True)
