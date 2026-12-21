"""Explain one original UNO Q /api/status response offline. Never enables a device."""

import argparse
import json
import math
from pathlib import Path

IDS = (10, 11, 12, 13, 14, 20, 21, 22, 23, 24, 30, 31, 32, 33, 34)


def number(x):
    return type(x) in (int, float) and math.isfinite(x)


def inspect_status(raw):
    """Separate age of the packet, validity of its fields, and the bench limits."""
    if not isinstance(raw, dict):
        raise TypeError("status object")
    errors = []
    runtime = raw.get("mcu_runtime")
    if not isinstance(runtime, dict):
        runtime = {}
    if not (
        raw.get("mode") == "shadow"
        and all(
            raw.get(k) is False
            for k in (
                "enabled",
                "arming",
                "fault_hold",
                "mcu_watchdog",
                "mcu_calibrating",
                "mcu_servo_debug",
            )
        )
        and raw.get("last_error") == ""
        and raw.get("command") == [0, 0, 0]
        and all(number(x) for x in raw["command"])
        and type(runtime.get("servo_writes")) is int
        and runtime["servo_writes"] == 0
    ):
        errors.append("idle_unverified")
    feedback = raw.get("feedback_age_ms")
    if not number(feedback) or not 0 <= feedback < 75:
        errors.append("feedback_age")
    mask = raw.get("raw_mask")
    valid = type(mask) is int and 0 <= mask < 1 << len(IDS)
    present = [motor for i, motor in enumerate(IDS) if valid and mask & (1 << i)]
    if not valid or len(present) != len(IDS):
        errors.append("encoder_coverage")
    if (
        raw.get("motors") != list(IDS)
        or raw.get("servo_ids") != present
        or raw.get("missing_joint_ids") != [x for x in IDS if x not in present]
    ):
        errors.append("motor_identity")
    if raw.get("imu_ok") is not True:
        errors.append("imu_unavailable")
    if raw.get("servo_alarms") != {}:
        errors.append("alarms_or_missing")
    if raw.get("full_robot_ready") is not True or raw.get("control_ready") is not True:
        errors.append("controller_not_ready")
    age = raw.get("voltage_age_ms")
    fresh = number(age) and 0 <= age <= 3000
    if not fresh:
        errors.append("voltage_age")
    voltages = raw.get("servo_voltage_v")
    if not isinstance(voltages, dict):
        voltages = {}
    # Zero in the runtime diagnostics and an empty cache are not a 0 V measurement.
    values = {m: v for m in IDS if number(v := voltages.get(str(m))) and v > 0}
    if len(values) != len(IDS) or set(voltages) != set(map(str, IDS)):
        errors.append("voltage_coverage")
    outside = [m for m, v in values.items() if not 7.5 <= v <= 8.6] if fresh else []
    if outside:
        errors.append("voltage_out_of_range")
    return {
        "hardware_clearance": False,
        "blockers": errors,
        "encoder_count": len(present) if valid else None,
        "imu_ok": raw.get("imu_ok") is True,
        "voltage_channels": len(values) if fresh else 0,
        "voltage_range_v": [min(values.values()), max(values.values())]
        if values and fresh
        else None,
        "outside_ids": outside,
        "feedback_age_ms": feedback if number(feedback) else None,
        "voltage_packet_age_ms": age if number(age) else None,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("snapshot", type=Path)
    payload = json.loads(parser.parse_args().snapshot.read_bytes())
    result = inspect_status(payload.get("raw", payload))
    print(json.dumps(result, allow_nan=False))
    raise SystemExit(int(bool(result["blockers"])))
