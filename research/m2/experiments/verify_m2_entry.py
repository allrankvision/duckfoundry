"""Replay the M1 hold incident locally. All transport is replaced with test doubles."""

import argparse
import json
import sys
import tempfile
import time
from pathlib import Path
from unittest.mock import Mock, patch

from supported_hold import run
from verify_xgo_bench import Rig, compile_rig

ROOT = Path(__file__).resolve().parents[1]
FIXTURE = Path(__file__).parent / "fixtures/m2-entry/input.json"


def controller_replay(frames, early_ack, data_dir, candidate=None):
    import wire
    from motion_calibration import AppController

    bridge = Mock()
    duck = AppController(bridge, data_dir=data_dir)
    duck.seq = 309
    commands = []
    sequence = [1374, 1376 if early_ack else 1375]
    if candidate and not early_ack:
        sequence.append(1376)
    sequence.append(1378)
    tilts = []
    for index, seq in enumerate(sequence):
        fb = frames[seq]
        flags = 0x20 | int(fb["imu_ok"]) | (2 if fb["enabled"] else 0)
        packet = wire.STATE.pack(
            b"DQS2",
            2,
            flags,
            fb["mask"],
            seq,
            fb["sample_us"],
            fb["imu_us"],
            fb["command_seq"],
            0,
            10000,
            0,
            0,
            0,
            0,
            0,
            0,
            -16384,
            0,
            0,
            0,
            *fb["angles"],
            *([0] * 15),
            *fb["targets"],
        )
        if candidate == "wrong_ack" and index == 2:
            fields = list(wire.STATE.unpack(packet))
            fields[7] -= 1
            packet = wire.STATE.pack(*fields)
        duck.receive(packet)
        if index == 0:
            duck.set_mode("hold")
        elif index == len(sequence) - 1:
            duck.set_mode("off")
        bridge.reset_mock()
        if candidate == "timeout" and index == 1:
            with patch(
                "controller.time.monotonic", return_value=time.monotonic() + 0.105
            ):
                duck.step()
        else:
            duck.step()
        if candidate:
            status = duck.status()
            tilts.append(status["bench_tilt_deg"])
            if index == 0:
                assert status["recovery"]["angle_deg"] is None

        sends = [
            wire.COMMAND.unpack(call.args[1])
            for call in bridge.notify.call_args_list
            if call.args[0] == "duck_command"
        ]
        if candidate and not sends:
            commands.append(None)
            continue
        assert len(sends) == 1
        cmd = sends[0]
        if cmd[4] == wire.ARM:
            assert list(cmd[7:]) == fb["angles"]
        commands.append(cmd[4])
    if candidate:
        expected = {
            "late": [1, None, 3, 0],
            "early": [1, 3, 0],
            "wrong_ack": [1, None, 0, 0],
            "timeout": [1, 0, 0, 0],
        }
        assert commands == expected[candidate], commands
        assert all(isinstance(v, float) and 0 <= v < 12 for v in tilts), tilts
        # Status uses fused gravity even when recovery is idle. Exercise the
        # conversion separately from the level IMU packets above.
        duck.filtered["grav"] = [0.5, 0.0, -(3**0.5) / 2]
        assert abs(duck.status()["bench_tilt_deg"] - 30) < 0.001
        duck.rx_time -= 0.08
        assert duck.status()["bench_tilt_deg"] is None
    else:
        assert commands == [wire.ARM, wire.HOLD if early_ack else wire.ARM, wire.DISARM]
    return commands


def hold_replay(samples, case, directory):
    directory.mkdir()
    row_index = 0
    commands = []

    def request(path, payload=None):
        nonlocal row_index
        if path == "/api/mode":
            commands.append(payload["mode"])
            return {}
        assert path == "/api/status"
        row = dict(samples[min(row_index, len(samples) - 1)])
        row_index += 1
        if case == "missing_before_hold" and row_index == 1:
            row["recovery"] = {}
        if case == "duplicate_off" and row["mode"] == "off":
            row["mcu_seq"] = samples[-1]["mcu_seq"]
        # Historical capture predates the dedicated tilt field. Preserve its missing values.
        row["bench_tilt_deg"] = row["recovery"].get("angle_deg")
        return row

    report = run(directory, request)["result"]
    assert not report["passed"] and report["error"] == "tilt_unknown"
    assert commands == ([] if case == "missing_before_hold" else ["hold", "off"])
    assert (
        report.get("confirmed_off")
        == {"recorded": True, "missing_before_hold": None, "duplicate_off": False}[case]
    )
    return {"commands": commands, **report}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "runtime",
        type=Path,
        help="XGO v0.3.9 application python directory with ONNX models",
    )
    parser.add_argument(
        "--sketch",
        type=Path,
        default=ROOT / ".tools/xgo-v0.3.9/sketch/sketch.ino",
        help="unmodified v0.3.9 MCU sketch",
    )
    parser.add_argument(
        "--candidate",
        action="store_true",
        help="exercise runtime with bench-status and bench-entry patches applied",
    )
    args = parser.parse_args()
    sys.path.insert(0, str(args.runtime.resolve()))
    fixture = json.loads(FIXTURE.read_text())
    frames = {r["seq"]: r for r in fixture["feedback"]}
    samples = fixture["samples"]
    with tempfile.TemporaryDirectory() as tmp:
        directory = Path(tmp)
        if args.candidate:
            results = {
                case: controller_replay(frames, case == "early", directory, case)
                for case in ("early", "late", "wrong_ack", "timeout")
            }
            print(json.dumps(results, indent=2))
            return
        result = {
            "incident": fixture["incident"],
            "modes": {"0": "DISARM", "1": "ARM", "3": "HOLD"},
            "delayed_ack": controller_replay(frames, False, directory),
            "early_ack": controller_replay(frames, True, directory),
            "tilt_cases": {
                case: hold_replay(samples, case, directory / case)
                for case in ("recorded", "missing_before_hold", "duplicate_off")
            },
        }
        lib = compile_rig(args.sketch, directory)
        measured = frames[1374]["angles"]
        for timing in ("delayed_ack", "early_ack"):
            rig = Rig(lib)
            try:
                states = [
                    rig.tick(mode, measured, measured) is not None
                    for mode in result[timing]
                ]
            finally:
                rig.close()
            assert states == [True, timing == "early_ack", False]
            result[timing + "_bench_enabled"] = states
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
