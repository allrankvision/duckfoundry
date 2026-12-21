"""Review two stock status and unloaded survey pairs without any device transport.

Only a caller with a separately verified stock release supplies the read callback.
A cache observation is not a continuous voltage record or proof of torque state.
"""
import argparse
import json
from pathlib import Path

from m2_status_survey import decode
from m2_stock_status import IDS, inspect_status, number


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def counter(value):
    require(type(value) is int and 0 <= value < 2**32, "invalid counter")
    return value


def status(raw):
    problems = inspect_status(raw)["blockers"]
    require(not problems, "status: " + ", ".join(problems))
    battery = raw["battery"]
    require(battery["phase"] == "normal" and battery["low"] is False
            and battery["below_threshold"] is False, "battery warning")
    require(number(raw["uptime_s"]) and raw["uptime_s"] >= 0, "uptime")
    runtime = raw["mcu_runtime"]
    require(counter(raw["mcu_seq"]) and counter(runtime["imu_seq"]), "missing sequence")
    return tuple(counter(n) for n in (
        raw["sequence_gaps"], runtime["reconnects"], runtime["imu_errors"],
        runtime["bridge_failures"], runtime["notify_drops"],
    ))


def survey(raw):
    require(raw["off_snapshot"] is True, "not unloaded")
    p = decode(bytes.fromhex(raw["packet"]))
    require(p.get("version") == 4 and p["valid"] == 32767 and p["seq"] > 0
            and p["complete"] == p["seq"] and p["incomplete"] == 0, "survey coverage")
    require(not any(p[k] for k in ("alarms", "alarm_mask", "last", "mismatch", "alarm_valid"))
            and not any(p["header"] + p["status"]), "survey alarm")
    require(all(75 <= v <= 86 for v in p["voltage"]), "survey voltage")
    return p


def review(read):
    """Request at most four saved envelopes in order. Fail before the next read."""
    end = 0

    def get(name, endpoint):
        nonlocal end
        envelope = read(name, endpoint)
        start, finish = envelope["start_ns"], envelope["end_ns"]
        require(type(start) is int and type(finish) is int and end <= start < finish,
                "overlapping or reversed host reads")
        end = finish
        return envelope["raw"]

    a = get("a", "status")
    counts = status(a)
    first = survey(get("pair1", "servo/status-pair"))
    # First cache may predate the opening status. Only the later survey
    # must fall inside the status bracket. Never infer a shared sample time.
    last = survey(get("pair2", "servo/status-pair"))
    require(last["seq"] > max(first["seq"], a["mcu_seq"]), "survey did not advance")
    require(first["delivery"] == last["delivery"], "survey delivery changed")
    b = get("b", "status")
    require(status(b) == counts, "runtime counters changed")
    require(b["uptime_s"] > a["uptime_s"]
            and b["mcu_runtime"]["imu_seq"] > a["mcu_runtime"]["imu_seq"]
            and b["mcu_seq"] >= last["seq"], "counter discontinuity")
    samples = {
        "a": [a["servo_voltage_v"][str(m)] for m in IDS],
        "pair1": [v / 10 for v in first["voltage"]],
        "pair2": [v / 10 for v in last["voltage"]],
        "b": [b["servo_voltage_v"][str(m)] for m in IDS],
    }
    minima = {}
    for i, motor in enumerate(IDS):
        low = min(row[i] for row in samples.values())
        minima[motor] = dict(volts=low, sources=[k for k, row in samples.items() if row[i] == low])
    return {
        "minima": minima,
        "minimum_v": min(v["volts"] for v in minima.values()),
        "snapshot_minimum_v": {key: min(row) for key, row in samples.items()},
        "status_seq": [a["mcu_seq"], b["mcu_seq"]],
        "survey_seq": [first["seq"], last["seq"]],
        "first_survey_minus_opening_frames": first["seq"] - a["mcu_seq"],
        "hardware_clearance": False,
        "continuous_coverage": False,
        "boot_verified": False,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    directory = parser.parse_args().directory
    print(json.dumps(review(lambda name, _: json.loads((directory / (name + ".json")).read_bytes())),
                     allow_nan=False))
