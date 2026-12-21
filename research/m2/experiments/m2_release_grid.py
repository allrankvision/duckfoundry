"""Rank passive simulation variants on one archive and score on the other."""

import json
import sys
from concurrent.futures import ProcessPoolExecutor
from itertools import product

import numpy as np
from m2_release_axis import SCALES, SCOPES
from m2_release_transfer import OFFSETS, replay, require, windows

ARCHIVES = ("charged", "onsite")
MODES = ("sliding", *SCALES, "nominal")
PARAMS = [
    (mode, peak, scope)
    for mode, peak, scope in product(MODES, (6, 12), SCOPES)
    if scope != "neither" or peak == 12
]


def sample(job):
    row, solver, mode, peak = job
    return [
        dict(archive=row["archive"], peak=peak, **r)
        for r in replay((row, solver, "raw", "slope"), mode, peak)
        if (mode, peak, r["scope"]) in PARAMS
    ]


def review(records):
    data = {}
    for r in records:
        uid = (r["archive"], r["name"], r["seq"])
        param = r["ankle"], r["peak"], r["scope"]
        k = (r["solver"], uid, param)
        require(
            k not in data and r["quiet"] and r["hardware_clearance"] is False,
            "duplicate or invalid",
        )
        x = np.asarray(r["rmse"])
        require(
            x.shape == (5, 6) and np.isfinite(x).all() and (x >= 0).all(), "bad metrics"
        )
        data[k] = x
    ids = sorted(
        (r["archive"], r["name"], r["seq"]) for r in windows() if not r["excluded"]
    )
    require(
        [sum(i[0] == a for i in ids) for a in ARCHIVES] == [16, 6]
        and set(data) == set(product(("original", "elliptic"), ids, PARAMS)),
        "coverage",
    )
    for solver in ("original", "elliptic"):
        for held in ARCHIVES:
            train = [i for i in ids if i[0] != held]
            test = [i for i in ids if i[0] == held]
            require(not {i[1] for i in train} & {i[1] for i in test}, "overlap")

            def losses(subset, p, solver=solver):
                return np.stack([data[solver, i, p] for i in subset])

            best = min(PARAMS, key=lambda p: losses(train, p)[:, 2, :].mean())
            chosen = losses(test, best)
            stock = losses(test, ("nominal", 12, "both"))
            yield {
                "solver": solver,
                "held": held,
                "size": len(test),
                "selection": best,
                "train": losses(train, best)[:, 2, :].mean(),
                "candidate": chosen[:, 2, :].mean(axis=0).tolist(),
                "original": stock[:, 2, :].mean(axis=0).tolist(),
                "improved": (chosen[:, 2, :] < stock[:, 2, :]).sum(axis=0).tolist(),
                "better_windows": int(
                    (chosen[:, 2, :].mean(axis=1) < stock[:, 2, :].mean(axis=1)).sum()
                ),
                "offsets_us": OFFSETS,
                "change_by_offset": (chosen - stock).mean(axis=(0, 2)).tolist(),
                "hardware_clearance": False,
            }


if __name__ == "__main__":
    if sys.argv[1] == "review":
        for result in review(map(json.loads, sys.stdin)):
            print(json.dumps(result, allow_nan=False))
    else:
        require(sys.argv[1] == "run", "mode")
        tasks = product(
            (r for r in windows() if not r["excluded"]),
            ("original", "elliptic"),
            MODES,
            (6, 12),
        )
        with ProcessPoolExecutor(max_workers=4) as pool:
            for group in pool.map(sample, tasks):
                for r in group:
                    print(json.dumps(r, allow_nan=False), flush=True)
