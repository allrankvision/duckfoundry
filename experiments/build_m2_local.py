"""UNO Q build inputs. Only the build path used by the powered controller is included."""

import hashlib
import json
import shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TOOLCHAIN = ROOT / ".tools/unoq-bench-build"
BASE = ROOT / "runs/m2-dynamic-20261217/candidate"
FW = ROOT / "experiments/firmware"
MOTORS = tuple(i for first in (10, 20, 30) for i in range(first, first + 5))


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def idle(s):
    volts = s["servo_voltage_v"]
    if (
        s["enabled"] is not False
        or s["arming"] is not False
        or s["mode"] != "shadow"
        or s["command"] != [0, 0, 0]
        or s["fault_hold"] is not False
        or s["last_error"]
        or s["mcu_runtime"]["servo_writes"] != 0
        or s["mcu_watchdog"] is not False
        or s["servo_alarms"] != {}
        or s["imu_ok"] is not True
        or s["raw_mask"] != 32767
        or s["mcu_calibrating"] is not False
        or s["mcu_servo_debug"] is not False
        or not 0 <= s["feedback_age_ms"] < 75
        or not 0 <= s["voltage_age_ms"] <= 3000
        or set(volts) != set(map(str, MOTORS))
        or not all(7.5 <= v <= 8.6 for v in volts.values())
    ):
        raise ValueError("Invalid idle state, feedback or voltage")


def array(values):
    return (
        "{"
        + ",".join(
            array(v)
            if isinstance(v, (tuple, list))
            else "-1"
            if v is None
            else f"{v:.12e}f"
            if isinstance(v, float)
            else str(v)
            for v in values
        )
        + "}"
    )


def data(folder):
    state = json.loads((folder / "initial.json").read_bytes())["end"]["raw"]
    idle(state)
    cal = state["imu_calibration"]
    if (
        cal["method"] != "offset"
        or not cal["calibrated"]
        or state["deployment"]["gravity_tau_s"] != 0.3
    ):
        raise ValueError("unexpected fusion configuration")
    chains = json.loads((folder / "binding.json").read_bytes())["chains"]
    if [[l[0] for l in c] for c in chains] != [
        list(range(i, i + 5)) + [None] for i in (0, 5)
    ]:
        raise ValueError("unexpected kinematics")
    return (
        "constexpr V accOffset=" + array(cal["acc_offset_ms2"]) + ";\n"
        "constexpr V gyroOffset=" + array([-x for x in cal["gyro_zero_dps"]]) + ";\n"
        "constexpr Link legs[2][6]=" + array(chains) + ";\n"
    )


def replace(text, token, replacement):
    if text.count(token) != 1:
        raise ValueError(token)
    return text.replace(token, replacement)


def prepare(folder, dest):
    manifest = json.loads((folder / "base/.cache/xgoduck-stm32.json").read_bytes())
    for name, sha in manifest["inputs"].items():
        if not name.startswith("sketch/"):
            continue
        src = folder / "base" / name
        if not src.exists():
            src = BASE / name
        if digest(src) != sha:
            raise ValueError(name)
        dst = dest / name
        dst.parent.mkdir(exist_ok=True, parents=True)
        shutil.copyfile(src, dst)
    (dest / "m2_local_data.h").write_text(data(folder))
    hdr = dest / "sketch/measured_seat_session.h"
    code = replace(
        (FW / "m2_local_entry.h").read_text(),
        '#include "m2_local_data.h"',
        data(folder),
    )
    hdr.write_text(
        hdr.read_text() + "\n" + code + "\n" + (FW / "m2_local_monitor.h").read_text()
    )
    ino = dest / "sketch/sketch.ino"
    s = ino.read_text()
    s = replace(
        s,
        "K_THREAD_STACK_DEFINE(controlStack, 4096)",
        "K_THREAD_STACK_DEFINE(controlStack, 8192)",
    )
    s = replace(s, "cmd.mode <= POSTURE_CYCLE", "cmd.mode == DISARM")
    s = replace(
        s,
        "if (valid) { pendingCal",
        "if (valid && request.command.op == CAL_EXIT) { pendingCal",
    )
    s = replace(
        s,
        "if (valid) {\n    if (!servoPending",
        "if (valid && (pkt.op == SERVO_EXIT || pkt.op == SERVO_READ_RUN_GAINS || pkt.op == SERVO_READ_PROTECTION)) {\n    if (!servoPending",
    )
    s = replace(
        s,
        '  provideRoute("duck_posture_status", readPostureStatus);',
        '  provideRoute("duck_posture_status", readPostureStatus);\n  provideRoute("duck_m2_read", readLocalResult);',
    )
    s = replace(
        s,
        "    s.workUs = micros()-start;",
        """    localObserve(s, !abnormalStateReply && !servoReplyDetail.invalidPositionMask &&
      voltage.servoMask==32767 && !servoWrites && !busTaken && bridgeSessionReady(), voltage);
    s.workUs = micros()-start;""",
    )
    ino.write_text(s)
