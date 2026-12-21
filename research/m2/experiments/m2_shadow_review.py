"""Reconcile local shadow executions with the two archived timing formats."""

import json
import math
import struct
from bisect import bisect_right
from itertools import groupby, pairwise

if __package__:
    from . import m2_cpu_load, m2_shadow_events
    from . import m2_host_timing as host
    from . import m2_shadow_load as shadow
else:
    import m2_cpu_load
    import m2_host_timing as host
    import m2_shadow_events
    import m2_shadow_load as shadow

require = host.require
WARM = tuple(
    "xgoduck_" + n + ".onnx"
    for n in (
        "pick",
        "roulade",
        "sitstand",
        "roller",
        "ballkick_left",
        "ballkick_right",
        "getup",
    )
)


def in_window(seq):
    return 3000 <= seq <= 3063


def check_input(event, samples, previous):
    # Policy input is in radians, in policy order. No velocity, manual
    # command, or previous actuator target is supplied by the replay.
    seq = event["source_seq"]
    angles = [0.0] * 15
    if samples is not None and in_window(seq):
        angles = shadow.SENSORS.unpack_from(
            samples, (seq - 3000) * shadow.SENSORS.size
        )[6:]
    order = (0, 1, 2, 3, 4, 10, 11, 12, 13, 5, 6, 7, 8, 9)
    home = (0, -5, -22, -2, 20, 0, 5, 22, 2, -20, 20, 20, 0, 0, 0)
    obs = event["obs"]
    require(
        all(
            abs(obs[6 + i] - math.radians(angles[axis] - home[axis])) < 1e-7
            for i, axis in enumerate(order)
        )
        and not any(obs[20:34])
        and obs[34:48] == previous
        and not any(obs[48:]),
        "wrong shadow input",
    )


def tapes(files, rows, missed, inside=in_window):
    # The original observer saves the *preceding* RX when the next frame
    # arrives. Its final frame has no successor, unlike the new recorder.
    published = [e for e in rows if e.outcome == host.PUBLISHED and e.source >= 2000]
    require(len(published) > 1, "tape too short")
    rx = list(struct.iter_unpack("<16I2Q", files["tape0.bin"]))
    require(len(rx) == len(published) - 1, "tape RX count")
    for row, e in zip(rx, published[:-1], strict=True):
        require(
            row[:3] == (e.source, e.sample_us, e.sample_us)
            and row[7:9] == (225, 32767)
            and not any(row[9:16])
            and row[16:] == (e.rx_ns, e.point),
            "tape RX mismatch",
        )
    sent = [e for e in rows if e.outcome == host.SENT and e.source >= 2000]
    tx = list(struct.iter_unpack("<5I2Q", files["tape1.bin"]))
    require(len(tx) == len(sent) > 0, "tape TX count")
    prior = 0
    for row, e in zip(tx, sent, strict=True):
        require(
            row[:4] == (e.command, e.source, e.sample_us, 0)
            and prior <= row[4] <= missed
            and e.begin <= row[5] <= row[6] <= e.end,
            "tape TX mismatch",
        )
        prior = row[4]
    gc = list(struct.iter_unpack("<I2Q", files["tape2.bin"]))
    require(
        any(g == 2 and b <= published[0].requested for g, _, b in gc)
        and all(g in range(3) and 0 < a <= b for g, a, b in gc)
        and all(a[2] <= b[1] for a, b in pairwise(gc)),
        "GC tape",
    )
    return [e for e in sent if inside(e.source)]


def unique(rows):
    mapping = {r[0]: r for r in rows}
    require(
        len(mapping) == len(rows) and sorted(mapping) == [r[0] for r in rows],
        "shadow order",
    )
    return mapping


def groups(events):
    # Keep one cycle at a time, including during a full 30-minute replay.
    for expected, (cycle, items) in enumerate(
        groupby(events, key=lambda e: e["cycle"]), 1
    ):
        group = {}
        for e in items:
            require(
                cycle == expected
                and e["kind"] in ("tick", "inference", "submit")
                and e["kind"] not in group,
                "cycle record",
            )
            group[e["kind"]] = e
        require("tick" in group, "missing tick")
        yield cycle, group


def check_storage(data, d):
    if "packed_frames" not in data and "packed_cycles" not in d:
        return
    seconds = data.get("sustain")
    require(type(seconds) is int and 1 <= seconds <= 1800, "packed duration")
    capacity = (seconds + 90) * 100
    require(
        type(data.get("packed_frames")) is int
        and data["packed_frames"] == capacity
        and type(d.get("packed_cycles")) is int
        and d["packed_cycles"] == capacity // 2,
        "packed capacity",
    )
    require(
        all(len(data[key]) <= capacity for key in ("handlers", "aux"))
        and all(
            len(d[key]) <= capacity // 2 for key in ("compute", "warm", "observed")
        ),
        "packed table overflow",
    )


def check(data, files, rows):
    samples = files.get("sensors.bin")
    require(data.get("sensor_replay", False) is (samples is not None), "sensor mode")
    if samples is not None:
        shadow.checked(samples, shadow.SAMPLE_HASH)
    d = json.loads(files["shadow.json"])
    require(
        d["format"] == "M2-shadow-local-1"
        and d["pins"] == shadow.PIN
        and d["eligible_for_acceptance"] is False,
        "wrong shadow capture",
    )
    clock = d["clock"]
    require(clock["profile"] == "rt02" and clock["error"] is None, "shadow clock")
    check_storage(data, d)
    long = "sustain" in data
    require(long == ("events.bin" in files) == (d["events"] is None), "event format")

    # The archived IdleClock counts by *source*, irrespective of the
    # simulator's elapsed-time seal or a shortened pilot run.
    def inside(seq):
        return 3000 <= seq < 183000 if long else in_window(seq)

    window = tapes(files, rows, d["missed"], inside)
    tx_slots = [e.source // 2 for e in window]
    require(
        len(window) == clock["sends"] > 0
        and (tx_slots[0], tx_slots[-1]) == (clock["first"], clock["last"])
        and sum(b - a - 1 for a, b in pairwise(tx_slots)) == clock["skipped"],
        "slot count",
    )
    published = [e for e in rows if e.outcome == host.PUBLISHED]
    times = [e.end for e in published]

    def current(ns):
        index = bisect_right(times, ns) - 1
        return published[index].source if index >= 0 else None

    events = m2_shadow_events.read(files["events.bin"]) if long else d["events"]
    observed, compute, warm = map(unique, (d["observed"], d["compute"], d["warm"]))
    require(compute and warm, "cycle coverage")
    for i, (_, name, start, end, cpu) in enumerate(warm.values()):
        require(name == WARM[i % 7] and start <= end and cpu >= 0, "preheat order")
    count = obsolete = inferred = warmed = 0
    durations = []
    previous = [0.0] * 14
    last = data["clocks"]["start"]
    final = 0
    pending = False
    for cycle, group in groups(events):
        require(not pending, "incomplete previous step")
        final = cycle
        tick = group["tick"]
        require(
            tick["mode"] == "shadow" and tick["epoch"] == 0 and last <= tick["ns"],
            "shadow tick",
        )
        last = tick["ns"]
        f = group.get("inference")
        submit = group.get("submit")
        require(
            (f is not None) == (cycle in compute)
            and (submit is not None) == (cycle in observed),
            "missing operation",
        )
        if f:
            _, name, begin, end, cpu = compute[cycle]
            require(
                name == f["model"] == shadow.MODEL
                and last <= begin <= end <= f["ns"]
                and cpu >= 0,
                "inference interval",
            )
            for key, n in (
                ("obs", 61),
                ("raw_action", 14),
                ("filtered_action", 14),
                ("policy_targets", 15),
            ):
                require(
                    len(f[key]) == n and all(math.isfinite(x) for x in f[key]),
                    "model shape",
                )
            check_input(f, samples, previous)
            previous = f["raw_action"]
            last = f["ns"]
        if submit:
            _, seq, latest, started, elapsed, point = observed[cycle]
            require(
                submit["command_mode"] == 0
                and submit["source_seq"] == seq
                and started <= tick["ns"]
                and last <= point <= submit["ns"]
                and (
                    current(point) == latest or (point < times[0] and 0 < latest < 2999)
                )
                and (
                    current(tick["ns"]) == seq
                    or (tick["ns"] < times[0] and 0 < seq < 2999)
                )
                and (not f or f["source_seq"] == seq)
                and (not f or f["policy_targets"] == submit["target"])
                and (0 < elapsed <= point - started if f else elapsed == 0),
                "shadow observation",
            )
            last = submit["ns"]
            if inside(seq):
                count += 1
                obsolete += latest != seq
                inferred += bool(f)
                warmed += cycle in warm
                durations.append(elapsed)
        else:
            require(
                f and f["ns"] >= data["clocks"]["stop"],
                "unexplained incomplete step",
            )
            pending = True
        if cycle in warm:
            require(warm[cycle][2] >= last, "early warm")
            last = warm[cycle][3]
    require(
        all(all(1 <= k <= final for k in m) for m in (observed, compute, warm)),
        "cycle coverage",
    )
    late = clock["late_starts"]
    listed = sum(a[1] for a in late)
    require(
        clock["steps"] == count > 0
        and clock["obsolete"] == obsolete
        and clock["longest_inference"] == max(durations)
        and listed <= clock["late_total"] <= d["missed"]
        and len(late) <= 128
        and (listed == clock["late_total"] or (long and len(late) == 128))
        and all(inside(a[0]) and a[1] > 0 for a in late),
        "clock totals",
    )
    pulse = d.get("cpu_pulse")
    m2_cpu_load.validate(pulse, data, compute)
    if data["case"] == "policy_cpu":
        require(
            current(pulse["request"]) is not None
            and current(compute[pulse["cycle"]][2])
            <= pulse["source"]
            <= current(pulse["request"]),
            "policy pulse feedback",
        )
    if data["case"] == "locked_cpu":
        require(
            all(
                r.release_lo <= pulse["begin"] or r.acquired >= pulse["end"]
                for r in rows
            ),
            "controller lock overlap",
        )
    if data["case"] == "inference":
        ((cycle, seq, start, end),) = d["delay"]
        require(
            in_window(seq)
            and seq >= data["trigger_seq"]
            and cycle in observed
            and in_window(observed[cycle][1])
            and start == compute[cycle][2]
            and start + data["stall_ms"] * 1000000 <= end <= compute[cycle][3],
            "inference delay",
        )
    else:
        require(not d["delay"], "unexpected inference delay")
    if data.get("stop_inference"):
        require(
            final not in observed
            and compute[final][2]
            <= data["clocks"]["stop"]
            <= data["clocks"]["returned"]
            <= compute[final][3],
            "late inference",
        )
    return {
        **(
            {"cycles": final, "late_examples_truncated": listed < clock["late_total"]}
            if long
            else {}
        ),
        "sensor_replay": samples is not None,
        "shadow_steps": count,
        "shadow_inferred": inferred,
        "shadow_warm": warmed,
        "shadow_changed": obsolete,
        "shadow_missed": clock["late_total"],
        "shadow_max_us": max(durations) / 1000,
        "disarm_sent": len(window),
        "idle_skipped": clock["skipped"],
    }
