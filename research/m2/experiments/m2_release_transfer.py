"""Offline transfer check of passive hip/knee motion using two sealed archives."""

import json
import sys
from concurrent.futures import ProcessPoolExecutor

import m2_settling as archive
import numpy as np
from m2_release_axis import ANKLE_MODES, SCOPES
from m2_release_pose import POLICY_IDS, UNIT, simulate
from m2_settling import IDS, counts, require

CHARGED = "78c1b43ad8d476b07cd9ebc675c71cb1a383d263d2d258951d526691b79b192c"
AXES = (12, 13, 14, 22, 23, 24)
OBS = [IDS.index(s) for s in AXES]
PRED = [POLICY_IDS.index(s) for s in AXES]
# At 100 Hz use the first 21 points at their actual sample times. The zero
# point is the first flag reporting off, not a known physical output edge.
TIMES = np.arange(21) * 10000
OFFSETS = (-20000, -10000, 0, 10000, 20000)


def archived():
    for key, base, pin in (
        ("charged", archive.ROOT.parent / "m2-controller-20261218-charged", CHARGED),
        ("onsite", archive.ROOT, archive.INDEX),
    ):
        entries = archive.read(base / "evidence.sha256", pin).decode().splitlines()
        for entry in entries:
            digest, path = entry.split(maxsplit=1)
            if not path.endswith("/trace.json"):
                continue
            p = archive.ROOT.parents[1] / path
            name = p.parent.name
            if key == "onsite" and name not in archive.NAMES:
                continue
            rows = json.loads(archive.read(p, digest))["rows"]
            for i in range(1, len(rows)):
                if rows[i - 1]["enabled"] and not rows[i]["enabled"]:
                    yield key, name, rows[i - 21 : i + 22]


def extract(key, name, rows):
    require(len(rows) == 43, "truncated window")
    edge = rows[21]
    meta = {
        "archive": key,
        "name": name,
        "seq": edge["seq"],
        "hardware_clearance": False,
    }
    require(rows[20]["enabled"] is True and edge["enabled"] is False, "bad edge")
    if edge["posture_status"] != 265:
        return dict(**meta, excluded="nonseat", phase=edge["posture_status"])
    require(
        rows[19]["posture_status"] == 260 and rows[20]["posture_status"] == 265,
        "wrong seating edge",
    )
    for i, r in enumerate(rows):
        archive.sample(r)
        require(
            r["epoch"] == edge["epoch"]
            and r["seq"] == edge["seq"] + i - 21
            and r["enabled"] is (i < 21)
            and type(r["watchdog"]) is bool,
            "session",
        )
        if i:
            require(
                0 < r["sample_us"] - rows[i - 1]["sample_us"] <= 20000
                and r["imu_us"] >= rows[i - 1]["imu_us"],
                "time",
            )
    stamp = np.array([r["sample_us"] - edge["sample_us"] for r in rows])
    require(
        stamp[0] <= -200000
        and stamp[-1] >= 200000
        and np.max(abs(stamp[21:42] - TIMES)) < 5000,
        "coverage",
    )
    stop = next(
        (
            i
            for i, r in enumerate(rows)
            if r["watchdog"] or (i >= 21 and r["posture_status"] != 265)
        ),
        None,
    )
    if stop is not None:
        return dict(
            **meta,
            excluded="fault",
            stop_us=int(stamp[stop]),
            stop_seq=rows[stop]["seq"],
        )
    raw = 2047 - np.asarray([counts(r["angles"], 1 / UNIT, 15) for r in rows])[:, OBS]
    return dict(
        **meta,
        excluded=None,
        pre=rows[16:21],
        pre_span=np.ptp(raw[:21], axis=0).tolist(),
        start=raw[20].tolist(),
        time_us=stamp[21:42].tolist(),
        delta=(raw[21:42] - raw[20]).tolist(),
    )


def windows():
    rows = [extract(*entry) for entry in archived()]
    require(
        len({(x["name"], x["seq"]) for x in rows}) == len(rows) == 26, "archive set"
    )
    require(
        [(x["name"], x["seq"], x["excluded"]) for x in rows if x["excluded"]]
        == [
            ("charge04", 5939, "fault"),
            ("charge05", 7136, "nonseat"),
            ("charge08", 3324, "nonseat"),
            ("charge11", 6796, "nonseat"),
        ],
        "unexpected exclusions",
    )
    return rows


def compare(observed, predicted, times):
    require(
        predicted.shape == (24, len(AXES)) and not predicted[0].any(), "model timeline"
    )

    # Before simulated release the last powered position is held fixed.
    def errors(offset):
        estimates = np.column_stack(
            [
                np.interp(np.array(times) + offset, np.arange(24) * 10000, column)
                for column in predicted.T
            ]
        )
        return np.sqrt(np.mean((estimates - observed) ** 2, axis=0)).tolist()

    return [errors(o) for o in OFFSETS]


def replay(job, ankle="nominal", peak=12):
    row, solver, init, velocity = job
    kwargs = {
        "original_solver": solver == "original",
        "level": init == "roll",
        "sole_gap": "equal" if init == "sole" else None,
        "method": velocity,
        "duration_ms": 230,
        "peak": peak,
    }
    data = []
    for scope in SCOPES:
        result = simulate(row["pre"], (0, 0), scope=scope, ankle=ankle, **kwargs)
        pred = result["ticks"][:, PRED]
        score = compare(row["delta"], pred, row["time_us"])
        data.append(
            {
                "name": row["name"],
                "seq": row["seq"],
                "solver": solver,
                "init": init,
                "velocity": velocity,
                "scope": scope,
                "ankle": ankle,
                "quiet": result["quiet"],
                "roll_deg": result["roll_deg"],
                "gap_mm": result["left_minus_right_mm"],
                "ticks": pred.tolist(),
                "rmse": score,
                "hardware_clearance": False,
            }
        )
    return data


def jobs(rows):
    for row in rows:
        if row["excluded"]:
            continue
        for solver in ("original", "elliptic"):
            for init in ("raw", "roll", "sole"):
                for velocity in ("slope", "zero"):
                    yield row, solver, init, velocity


if __name__ == "__main__":
    rows = windows()
    if sys.argv[1] == "history":
        for r in rows:
            r.pop("pre", None)
            print(json.dumps(r, allow_nan=False))
    else:
        require(sys.argv[1] in ("simulate", "ankle"), "unknown mode")
        tasks = [
            (job, mode)
            for job in jobs(rows)
            for mode in ANKLE_MODES
            if (sys.argv[1] == "simulate" and mode == "nominal")
            or (sys.argv[1] == "ankle" and job[2:] == ("raw", "slope"))
        ]
        with ProcessPoolExecutor(max_workers=4) as pool:
            for group in pool.map(replay, *zip(*tasks, strict=True)):
                for r in group:
                    print(json.dumps(r, allow_nan=False), flush=True)
