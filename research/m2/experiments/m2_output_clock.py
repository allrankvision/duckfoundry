"""Recover timing bounds from sparse MCU logs. No device access."""

import io
import itertools
import json
import tarfile

from m2_settling import INDEX, NAMES, ROOT, read, require
from m2_tx_review import YAW, checked, extract

MASK = 2**32 - 1


def bounds(previous, current, event):
    seq = event["decision_seq"]
    require(previous["seq"] + 1 == current["seq"] == seq, "unpaired frame")
    require(
        previous["epoch"] == current["epoch"]
        and all(
            r["enabled"]
            and r["imu_ok"]
            and not r["watchdog"]
            and r["posture_status"] == 258
            for r in (previous, current)
        ),
        "not holding",
    )
    gap = (current["sample_us"] - previous["sample_us"]) & MASK
    age = (current["sample_us"] - current["imu_us"]) & MASK
    tail = event["imu_to_flush_us"]
    lead = event["previous_flush_to_imu_us"]
    require(
        type(tail) is int
        and type(lead) is int
        and 0 < gap <= 20000
        and age <= tail <= 20000
        and abs(lead) <= 20000,
        "invalid timestamps",
    )
    # Origin = previous state sample. Use a signed interval when the current
    # IMU read completed before the preceding flush returned.
    prev_flush = gap - age - lead
    flush = gap - age + tail
    require(
        0 <= prev_flush <= gap <= flush
        and prev_flush + ((previous["sample_us"] - previous["imu_us"]) & MASK) <= 20000,
        "flush order",
    )
    return {
        "seq": seq,
        "age_us": age,
        "previous_sample_to_flush_us": prev_flush,
        "sample_to_flush_us": flush - gap,
        "flush_gap_us": flush - prev_flush,
        "compute_start_gap_bounds_us": [gap - prev_flush, flush],
        "compute_duration_bounds_us": [0, flush - gap],
    }


def batches():
    pins = {
        p: h
        for h, p in (
            line.split(maxsplit=1)
            for line in read(ROOT / "evidence.sha256", INDEX).decode().splitlines()
        )
    }
    local = checked(
        YAW / "measured_seat_session.h",
        "a9db9e1f7aecea0d9ed8df557f879a692ba79ab0dad4deed6b65d7b2a4344319",
    )
    ino = checked(
        YAW / "sketch.ino",
        "a57dbd3af83554ec5729cbbb3c21152fe443d4ad64ca510abe587848ef74ba4d",
    )
    for name in NAMES:

        def get(file, trial=name):
            path = ROOT / trial / file
            return read(path, pins[str(path.relative_to(ROOT.parents[1]))])

        with tarfile.open(
            fileobj=io.BytesIO(get("bench-files.tar.gz")), mode="r:gz"
        ) as files:
            for file, ref, first, last in [
                (
                    "measured_seat_session.h",
                    local,
                    "struct HoldLog {",
                    "static HoldLog holdLog;",
                ),
                (
                    "measured_seat_session.h",
                    local,
                    "static void output(const uint16_t* raw",
                    "static void serviceGain",
                ),
                (
                    "measured_seat_session.h",
                    local,
                    "  runtime.sample(f,micros()",
                    "      holdLog.observe(session,f,flushed",
                ),
                (
                    "sketch.ino",
                    ino,
                    "    sampledImu = readImuSnapshot();",
                    "    enabled=duckbus::drive;",
                ),
            ]:
                text = files.extractfile("sketch/" + file).read().decode()
                require(
                    extract(text, first, last) == extract(ref, first, last),
                    "changed timing path",
                )
        rows = json.loads(get("trace.json"))["rows"]
        by_seq = {r["seq"]: r for r in rows}
        require(len(by_seq) == len(rows), "ambiguous sequence")
        selected = []
        for event in json.loads(get("live.json"))["hold_events"]:
            i = event["decision_seq"]
            selected.append(
                {
                    "trial": name,
                    "cycle": event["cycle"],
                    "kind": event["event"],
                    **bounds(by_seq[i - 1], by_seq[i], event),
                }
            )
        yield name, rows, selected


def events():
    for _, _, selected in batches():
        yield from selected


def alternatives():
    import subprocess
    import tempfile
    from pathlib import Path

    from m2_settling import counts, sample
    from m2_tx_trip import source

    src = source(False)
    for old, new in (
        (
            "  k_mutex_lock(&motorsMu,K_FOREVER);",
            """  trace.mark(Lock,micros());
  k_mutex_lock(&motorsMu,K_FOREVER);
  trace.mark(Locked,micros());""",
        ),
        (
            "  if(Serial1.write(prefixFF ? wire : buf, nLen + 6 + prefixFF)!=size_t(nLen+6+prefixFF))++busShort;",
            """  if(fun==0x83)trace.mark(Write,micros());
  auto n=Serial1.write(prefixFF ? wire : buf, nLen + 6 + prefixFF);
  if(fun==0x83){trace.bytes=n;trace.mark(Written,micros());}
  if(n!=size_t(nLen+6+prefixFF))++busShort;""",
        ),
        (
            "  Serial1.flush();++writes;",
            """  trace.mark(Flush,micros());
  Serial1.flush();++writes;
  trace.mark(Flushed,micros());""",
        ),
    ):
        require(src.count(old) == 1, "unknown port source")
        src = src.replace(old, new)
    with tempfile.TemporaryDirectory() as tmp:
        (Path(tmp) / "pinned_output.h").write_text(src)
        exe = Path(tmp) / "output"
        subprocess.run(
            [
                "clang++",
                "-std=c++17",
                "-DM2_OFFLINE_REPLAY",
                "-O2",
                "-I",
                tmp,
                str(Path(__file__).with_suffix(".cpp")),
                "-o",
                str(exe),
            ],
            check=True,
        )
        for name, rows, selected in batches():
            spans = {
                e["seq"]: e["sample_to_flush_us"]
                for e in selected
                if e["trial"] == name
            }
            payload = "".join(
                sample(r)
                + f" {int(r['enabled'])} {int(not r['enabled'] and n['enabled'])} {spans.get(r['seq'], 0)}\n"
                for r, n in itertools.pairwise(rows)
            )
            lines = subprocess.check_output(
                [str(exe)], input=payload, text=True
            ).splitlines()
            require(len(lines) == 2 * len(spans), "missing event")
            for line in lines:
                seq, t, imu, *data = map(int, line.split())
                i = seq - rows[0]["seq"]
                require(
                    rows[i]["sample_us"] == t and rows[i]["imu_us"] == imu,
                    "time mismatch",
                )
                require(
                    counts(rows[i + 1]["targets"], 4095 / 360, 15) == data[9:],
                    "target mismatch",
                )
                yield name, seq, [(v - t) & MASK for v in data[:9]]


if __name__ == "__main__":
    print(
        json.dumps(
            {"archive": list(events()), "simulated": list(alternatives())}, indent=2
        )
    )
