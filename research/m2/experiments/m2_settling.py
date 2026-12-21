"""Offline cross-check of historical releases. Never grants motion clearance."""

import hashlib
import json
import os
import subprocess
import tempfile
from pathlib import Path

from m2_fault_latch import BASE, PIN
from m2_restore_audit import require, tree

ROOT = BASE.parents[2] / "m2-controller-20261218-onsite"
NAMES = ("diag01", "diag02", "yaw01", "yaw02")
IDS = (10, 11, 12, 13, 14, 20, 21, 22, 23, 24, 30, 31, 32, 33, 34)
INDEX = "e083504aa00eb07ffcb39284cb37c70903fd0daef63fbae3cf85c01a53cc6d66"
DATA = "f3d6fa501d9904a40ae76fc569213a3a7db3028337402a7b409983553e05b933"


def read(path, digest):
    raw = path.read_bytes()
    require(hashlib.sha256(raw).hexdigest() == digest, "unexpected " + path.name)
    return raw


def build(folder, pins):
    tree(BASE, PIN)
    for name in ("m2_local_entry.h", "m2_local_data.h"):
        p = ROOT / ("p4_source" if name.endswith("entry.h") else "yaw01") / name
        (folder / name).write_bytes(
            read(p, DATA if name.endswith("data.h") else pins[str(p.relative_to(ROOT))])
        )
    for mode in ("raw", "archive"):
        extra = ["-DM2_ARCHIVE_FUSION"] if mode == "archive" else []
        subprocess.run(
            [
                os.getenv("CXX", "c++"),
                "-std=c++17",
                "-O2",
                "-DM2_OFFLINE_REPLAY",
                *extra,
                "-I",
                str(folder),
                "-I",
                str(BASE),
                str(Path(__file__).with_suffix(".cpp")),
                "-o",
                str(folder / mode),
            ],
            check=True,
        )


def counts(v, scale, n):
    require(len(v) == n and all(type(x) in (float, int) for x in v), "channels")
    out = [round(x * scale) for x in v]
    require(
        all(
            abs(x * scale - i) < 0.0001 and -32768 <= i <= 32767
            for x, i in zip(v, out, strict=True)
        ),
        "invalid quantization",
    )
    return out


def sample(r):
    require(
        r["mask"] == 32767 and r["imu_ok"] is True and r["servo_errors"] == [0] * 15,
        "unhealthy feedback",
    )
    values = [
        r["seq"],
        r["sample_us"],
        r["imu_us"],
        *counts(r["imu_acc_ms2"], 16384 / 9.8, 3),
        *counts(r["imu_gyro_dps"], 32, 3),
        *r["angles"],
        *r["fused_gravity"],
        *r["gyro_corrected"],
    ]
    require(len(values) == 30, "bad shape")
    return " ".join(map(str, values))


def summarize(rows, a, b):
    require(0 < a < b < len(rows), "incomplete release")
    # Once off, stop at the first phase transition, including failed cycles.
    require(
        rows[a - 1]["enabled"]
        and not rows[a]["enabled"]
        and rows[a]["posture_status"] == 265,
        "off edge",
    )
    off = rows[a:b]
    require(
        off
        and all(
            not r["enabled"] and r["posture_status"] == 265 and not r["watchdog"]
            for r in off
        ),
        "bad settling interval",
    )
    q = [counts(r["angles"], 4095 / 360, 15) for r in rows[a - 1 : b]]
    delta = [x - y for x, y in zip(q[0], q[-1], strict=True)]

    def elapsed(r):
        return (r["sample_us"] - off[0]["sample_us"]) & 0xFFFFFFFF

    require(elapsed(off[-1]) >= 700000, "short off window")
    # Include the boundary sample, so a rounded 690 ms span cannot pass as 700 ms.
    first_tail = max(
        i
        for i, r in enumerate(off)
        if elapsed(off[-1]) - elapsed(r) >= 700000
        and (off[-1]["imu_us"] - r["imu_us"]) & 0xFFFFFFFF >= 700000
    )
    tail = range(first_tail, len(off))
    spans = [max(x) - min(x) for x in zip(*(q[i + 1] for i in tail), strict=True)]
    final = off[-1]["raw"]
    worst, axis = min((abs(final[k + 1]), IDS[final[k]]) for k in (2, 4))
    peak = max(range(15), key=lambda i: abs(delta[i]))
    transition = rows[b]
    require(
        not transition["enabled"]
        and not transition["watchdog"]
        and transition["posture_status"] in (263, 264),
        "unknown exit",
    )
    settled = [
        r
        for r in off
        if elapsed(r) >= 700000
        and ((r["imu_us"] - off[0]["imu_us"]) & 0xFFFFFFFF) >= 700000
        and r["raw"][1] == 4
    ]
    last_change = max(
        (elapsed(r) for i, r in enumerate(off) if q[i] != q[i + 1]), default=None
    )
    next_on = None
    if transition["posture_status"] == 263:
        j = b
        while j < len(rows) and not rows[j]["enabled"]:
            require(
                rows[j]["posture_status"] == 263 and not rows[j]["watchdog"],
                "aborted preparation",
            )
            j += 1
        require(
            j < len(rows)
            and rows[j]["posture_status"] == 257
            and not rows[j]["watchdog"],
            "missing capture",
        )
        current = counts(rows[j]["angles"], 4095 / 360, 15)
        target = counts(rows[j]["targets"], 4095 / 360, 15)
        next_on = {
            "seq": rows[j]["seq"],
            "elapsed_us": elapsed(rows[j]),
            "goal_error": max(abs(a - b) for a, b in zip(current, target, strict=True)),
            "drift_since_settling": max(
                abs(a - b) for a, b in zip(current, q[-1], strict=True)
            ),
        }
    else:
        require(not any(r["enabled"] for r in rows[b:]), "unexpected continuation")
    return {
        "off": off[0]["seq"],
        "last": off[-1]["seq"],
        "frames": len(off),
        "elapsed_us": elapsed(off[-1]),
        "fixed_error": worst,
        "fixed_id": axis,
        "signed_delta": delta,
        "largest_change_id": IDS[peak],
        "largest_change": delta[peak],
        "span_700ms": max(spans),
        "raw": final[1],
        "archive": off[-1]["archive"][1],
        "disagree": sum(r["raw"][1] != r["archive"][1] for r in off),
        "first_settled_us": elapsed(settled[0]) if settled else None,
        "last_encoder_change_us": last_change,
        "next_on": next_on,
        "exit_elapsed_us": elapsed(transition),
        "exit_imu_elapsed_us": (transition["imu_us"] - off[0]["imu_us"]) & 0xFFFFFFFF,
        "next_phase": transition["posture_status"],
        "hardware_clearance": False,
    }


def run():
    pins = {
        p.split(ROOT.name + "/", 1)[1]: h
        for h, p in (
            line.split(maxsplit=1)
            for line in read(ROOT / "evidence.sha256", INDEX).decode().splitlines()
        )
        if ROOT.name + "/" in p
    }
    result = []
    with tempfile.TemporaryDirectory() as d:
        folder = Path(d)
        build(folder, pins)
        for name in NAMES:

            def get(file, name=name):
                path = name + "/" + file + ".json"
                return json.loads(read(ROOT / path, pins[path]))

            rows = get("trace")["rows"]
            cycles = get("windows")[name]["cycles"]
            payload = "\n".join(map(sample, rows)) + "\n"
            for mode in ("raw", "archive"):
                lines = subprocess.check_output(
                    [str(folder / mode)], input=payload, text=True
                ).splitlines()
                for index, (r, line) in enumerate(zip(rows, lines, strict=True)):
                    r[mode] = list(map(int, line.split()))
                    require(
                        r[mode][0] == r["seq"] and r["seq"] == rows[0]["seq"] + index,
                        "index",
                    )
            edges = [
                i
                for i in range(1, len(rows))
                if rows[i - 1]["enabled"] and not rows[i]["enabled"]
            ]
            for i, (a, c) in enumerate(zip(edges, cycles, strict=True), 1):
                require(
                    c["end"] == rows[a - 1]["seq"] and c["windows"]["planned_release"],
                    "unplanned edge",
                )
                b = a
                while b < len(rows) and rows[b]["posture_status"] == 265:
                    b += 1
                result.append({"name": name, "cycle": i, **summarize(rows, a, b)})
    return result


if __name__ == "__main__":
    print(json.dumps(run()))
