"""Review only the previously accepted charge cycles, using their own pinned sessions."""

import csv
import json
import subprocess
import tempfile
from pathlib import Path

from m2_balance_clock import instrument
from m2_settling import ROOT, counts, read, require, sample

HISTORY = ROOT.parent / "m2-controller-20261218-charged"
PINS = {
    "charge05": "79cbeb3d2ec6cb784126f780eddb61433e7cfadf600ababc1b4796eebe603e13",
    "charge10": "6cb44a36ca83124c43a37dc77b8b6ee97e775eb69466c321fb38a37dc565aa3e",
    "charge11": "2d3529f464a07154cfe8f634be6acf8d64c564fb22a0e2aa4fe0910129771cba",
    "charge12": "ae9aa7a61cf44fe992deb3efa2233b5d3c9664c78029934a67b006c975dd3467",
    "charge15": "c225f1ed54a0c6306f6a28409b4f421a98e6ab08cc4e033fb3d56dabe3989f20",
}


def history():
    cycles = list(
        csv.DictReader(
            read(
                HISTORY / "cycles.csv",
                "cb31060e192dde43ea193e81b1fab1659184ce9950f15fc1cfeda7715decfad7",
            )
            .decode()
            .splitlines()
        )
    )
    pins = {
        p: h
        for h, p in (
            x.split(maxsplit=1)
            for x in read(
                HISTORY / "evidence.sha256",
                "78c1b43ad8d476b07cd9ebc675c71cb1a383d263d2d258951d526691b79b192c",
            )
            .decode()
            .splitlines()
        )
    }
    accepted = [c for c in cycles if c["accepted"] == "1"]
    require({c["trial"] for c in accepted} == set(PINS), "trial set")
    for name, digest in PINS.items():
        subset = [c for c in accepted if c["trial"] == name]
        folder = ROOT.parent / "m2-adaptive-20261218/powered" / name
        path = folder / "trace.json"
        trace = json.loads(read(path, pins[str(path.relative_to(ROOT.parents[1]))]))[
            "rows"
        ]
        rows = [r for r in trace if r["seq"] <= int(subset[-1]["last"]) + 1]
        code = read(folder / "sketch/measured_seat_session.h", digest).decode()
        end = code.index("} // namespace m2local", code.index("struct Session {"))
        source = "\n".join(code[:end].splitlines()[195:]) + "\n}"
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "session.h").write_text(instrument(source))
            exe = Path(tmp) / "history"
            subprocess.run(
                [
                    "clang++",
                    "-std=c++17",
                    "-DM2_OFFLINE_REPLAY",
                    "-DM2_CLOCK_REVIEW",
                    "-DM2_HISTORICAL_CLOCK",
                    "-O2",
                    "-I",
                    tmp,
                    str(Path(__file__).with_name("m2_imu_phase.cpp")),
                    "-o",
                    str(exe),
                ],
                check=True,
            )
            payload = "".join(
                sample(r)
                + f" {int(r['enabled'])} {int(not r['enabled'] and n['enabled'])}\n"
                for r, n in zip(rows, rows[1:] + rows[-1:], strict=True)
            )
            lines = subprocess.check_output(
                [str(exe)], input=payload, text=True
            ).splitlines()
        by_seq = {r["seq"]: r for r in rows}
        result = {
            r["seq"]: list(map(int, line.split()))
            for r, line in zip(rows, lines, strict=True)
        }
        for c in subset:
            repeat = best = mismatch = calls = quiet_best = 0
            quiet_start = None
            last = None
            extra = []
            streak = None
            for seq in range(int(c["first"]), int(c["last"]) + 1):
                r = by_seq[seq]
                (
                    n,
                    phase,
                    error,
                    out,
                    called,
                    prior,
                    control,
                    imu,
                    mask,
                    dt,
                    di,
                    quiet,
                    *goals,
                ) = result[seq]
                require(
                    seq == n
                    and not error
                    and (phase == 6) == (r["posture_status"] == 258),
                    f"phase {name} {seq}",
                )
                if phase != 6:
                    continue
                require(out and r["enabled"] and not r["watchdog"], "hold")
                mismatch += int(
                    counts(by_seq[seq + 1]["targets"], 4095 / 360, 15) != goals
                )
                if r["imu_us"] == by_seq[seq - 1]["imu_us"]:
                    repeat += 1
                    streak = None
                else:
                    if streak is None:
                        streak = r
                    best = max(
                        best, min(r[k] - streak[k] for k in ("sample_us", "imu_us"))
                    )
                if not quiet or streak is None:
                    quiet_start = None
                else:
                    if quiet_start is None:
                        quiet_start = r
                    quiet_best = max(
                        quiet_best,
                        min(r[k] - quiet_start[k] for k in ("sample_us", "imu_us")),
                    )
                if called:
                    calls += 1
                    if prior:
                        require(
                            last is not None
                            and [control, imu]
                            == [r[k] - last[k] for k in ("sample_us", "imu_us")],
                            "clock",
                        )
                    last = r
                    if mask:
                        extra.append([seq, control, imu, dt, di])
            yield [name, c["cycle"], repeat, best, quiet_best, calls, mismatch, extra]


if __name__ == "__main__":
    for name, cycle, repeat, best, quiet_best, calls, diff, extra in history():
        print(
            name,
            cycle,
            repeat,
            best,
            quiet_best,
            calls,
            diff,
            len(extra),
            max(extra, key=lambda x: max(x[1:3]), default=None),
        )
