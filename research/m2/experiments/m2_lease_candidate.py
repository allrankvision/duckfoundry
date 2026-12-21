"""Emit and exercise a one-file M2 host candidate in a fresh offline directory.

The application entry point is never imported. Workers use the staged modules,
synthetic requests and a sentinel in place of all device transport.
"""

import argparse
import collections
import hashlib
import inspect
import json
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import m2_luwu_host as host

BINDING = host.ROOT / "runs/m2-goal-p0return-20261220/stock/binding.json"
BIND_HASH = "22afb65f30b7e2a4e32ce482a871958f87f33c0d3effd0b41ed1524bef6b0982"
BASE_HASH = "e3cee9dd0b94981873585a54e3752a68909bfaecd95a3c54ff5003b81d19151d"
ACCESS = "motion_access.py"


def require(test, detail):
    if not test:
        raise ValueError(detail)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def inventory(files):
    return {name: sha(buf) for name, buf in sorted(files.items())}


def originals():
    binding = BINDING.read_bytes()
    require(sha(binding) == BIND_HASH, "binding mismatch")
    sources = {}
    for base in (host.RELEASE, host.HOST):
        for path in base.iterdir():
            if path.suffix in (".py", ".onnx"):
                require(path.is_file() and not path.is_symlink(), "unexpected input")
                sources[path.name] = path.read_bytes()
    for key, expected in json.loads(binding)["files"].items():
        if key.startswith("python/"):
            require(sha(sources[key[7:]]) == expected, key)
    tx = json.loads((host.RELEASE.parent / "transaction.json").read_bytes())
    for name in (ACCESS, "motion_calibration.py"):
        require(sha(sources[name]) == tx["after"]["python/" + name], name)
    require(
        sha(json.dumps(inventory(sources), sort_keys=True).encode()) == BASE_HASH,
        "base mismatch",
    )
    return sources


def candidate(before):
    require(sha(before) == host.PINS[ACCESS][1], "unexpected consumer")
    src = before.decode()
    for target, end in [("tick_speech", "@staticmethod"), ("tick", "def start(")]:
        start = src.index("    def " + target + "(")
        stop = src.index("    " + end, start)
        body = host.replace_once(
            src[start:stop], "self.controller.status()", "_m2_snapshot(self.controller)"
        )
        src = src[:start] + body + src[stop:]
    helper = host.replace_once(
        inspect.getsource(host.lease_snapshot),
        "def lease_snapshot(",
        "def _m2_snapshot(",
    )
    src += "\n\n" + helper
    compile(src, ACCESS, "exec")
    return src.encode()


def verify(path, expected):
    require(
        not path.is_symlink() and {p.name for p in path.iterdir()} == set(expected),
        "unexpected inventory",
    )
    for key, digest in expected.items():
        p = path / key
        require(
            not p.is_symlink() and p.is_file() and sha(p.read_bytes()) == digest, key
        )


class NoTransport:
    def __init__(self):
        self.attempts = []

    def __getattr__(self, name):
        self.attempts.append(name)
        raise AssertionError("unexpected device interface")


def check_age(wire, posture):
    require(posture.MAX_AGE_US == 75000, "M2 deadline")
    n = 0
    for now in (100000, 500):
        for age in (74999, 75000, 75001):
            stamp = (now - age) & 0xFFFFFFFF
            for name in ("imu", "stance_us", "supported_seat_us"):
                kw = {} if name == "imu" else {name: stamp}
                try:
                    payload = posture.heartbeat(
                        257, 1, now, stamp if not kw else now, 1.0, 0.0, "stand", **kw
                    )
                except ValueError as exc:
                    require(
                        name == "imu" and age >= 75000 and "Expired IMU" in str(exc),
                        name,
                    )
                else:
                    fields = wire.COMMAND.unpack(payload)
                    require(name != "imu" or age < 75000, "expired source accepted")
                    require(
                        fields[2] == (stamp if age < 75000 else now), "wrong source"
                    )
                    require(
                        tuple(fields[9:11])
                        == tuple(
                            float(name == x and age < 75000)
                            for x in ("stance_us", "supported_seat_us")
                        ),
                        "freshness",
                    )
                n += 1
    return n


def exercise(root):
    sys.path.insert(0, str(root))
    import controller
    import motion_access
    import motion_calibration
    import motion_feedback
    import posture_controller
    import posture_wire
    import speech_mouth
    import wire

    for m in (
        controller,
        motion_access,
        motion_calibration,
        motion_feedback,
        posture_controller,
        posture_wire,
        speech_mouth,
        wire,
    ):
        require(Path(m.__file__).parent == root, "module shadowed " + m.__name__)
    sink = NoTransport()
    c = posture_controller.PostureController(sink, data_dir=root.parent)
    require(c.mode == "shadow", "startup")
    ret = {}
    now = 10.0
    flags = {"no_imu": 2, "watchdog": 7, "disabled": 1}
    cases = (
        "ok",
        "missing",
        "no_imu",
        "watchdog",
        "disabled",
        "mask_leg",
        "mask_mouth",
        "grace",
        "expired_grace",
        "stall",
        "bridge",
        "fault",
        "arming",
        "seat",
        "tilted",
        "getup",
        "kick",
        "elapsed_kick",
        "obstacle",
        "stopped",
        "expired_session",
        "expired_action",
        "remote_disabled",
        "pending",
        "posture",
        "no_feedback",
        "ended",
        "power_hold",
        "load_failed",
        "early_prepare",
        "late_prepare",
        "expired_cockpit",
        "unknown_age",
    )
    variants = [(key, 5000, 5000) for key in cases]
    for age in (74999, 75000, 75001, 149999, 150000, 150001):
        variants.extend([("rx", age, 5000), ("echo", 5000, age)])
    # Compare full state transitions, including shutdown and source ownership.
    with patch("time.monotonic", return_value=now):
        for kind in (
            "move",
            "stand",
            "sit",
            "pick",
            "left_kick",
            "cockpit",
            "speech",
            "passive",
        ):
            for key, rx, echo in variants:
                name = f"{kind}/{key}/{rx}/{echo}"
                mode = {"posture": "posture_v1", "power_hold": "hold"}.get(
                    key, "policy"
                )
                c.mode, c.last_error, c.generation = mode, "", 1
                c._cancel_actions_locked()
                c.recovery.reset()
                c.recovery.angle_deg = 66.0 if key == "tilted" else 0.0
                if key == "getup":
                    c.recovery.phase = "getup"
                c._arm_deadline = 11.0 if key == "arming" else None
                c.arm_pending = False
                c._imu_load_failed = key == "load_failed"
                c._needs_centering = False
                c.bridge_recovery = key == "bridge"
                c.stall.phase = "retreat" if key == "stall" else "idle"
                c.fault_hold = key == "fault"
                c.filtered = {"grav": [0.0, 0.0, -1.0]}
                c.sitstand_phase = "sit" if key == "seat" else "idle"
                c.kick_side = "left"
                c.kick_until = {"kick": 11.0, "elapsed_kick": 9.0}.get(key, 0.0)
                c.input_source = {"cockpit": "cockpit", "passive": "web"}.get(
                    kind, "voice"
                )
                c.web_time = 9.0
                c.mouth = 0.0
                c.twist = [0.1, 0.0, 0.0] if kind in ("move", "cockpit") else [0.0] * 3
                c.rx_time = now - rx / 1e6
                c._servo_feedback_history.clear()
                c._forward_release.clear()
                c.forward_avoidance = None
                if key in ("stopped", "obstacle"):
                    c.forward_avoidance = SimpleNamespace(
                        status=lambda event=key: {
                            "enabled": True,
                            "forward_ready": event != "obstacle",
                            "stop_count": int(event == "stopped"),
                        }
                    )
                if key in ("grace", "expired_grace"):
                    c._servo_feedback_history.append(
                        (199, 1990000, 9.99 if key == "grace" else 9.75, 32767)
                    )
                mask = {
                    "missing": 0,
                    "mask_leg": 32766,
                    "mask_mouth": 16383,
                    "grace": 32766,
                    "expired_grace": 32766,
                }.get(key, 32767)
                c.feedback = (
                    None
                    if key == "no_feedback"
                    else wire.Feedback(
                        flags.get(key, 1 if key == "arming" else 3),
                        mask,
                        200,
                        2000000,
                        1999900,
                        100,
                        0xFFFFFFFF if key == "unknown_age" else echo,
                        10000,
                        4200,
                        0,
                        0,
                        0,
                        (0.0, 0.0, 9.8),
                        (0.0, 0.0, 0.0),
                        *[(0.0,) * 15] * 3,
                        servo_errors=bytes(15),
                    )
                )
                a = motion_access.MotionAccess(
                    c,
                    clock=lambda: now,
                    remote_allowed=lambda event=key: event != "remote_disabled",
                )
                a.voice_session, a.voice_seen = (
                    "test",
                    8.0 if key == "expired_session" else now,
                )
                a._log_action = lambda job=None: None
                a.standing_since, a.standing_observed = 8.0, 9.95
                a.remote_directions["r"] = "forward"
                if kind == "cockpit":
                    a.cockpit_driver = "pad"
                    a.cockpit_deadline = 9.0 if key == "expired_cockpit" else 11.0
                elif kind == "speech":
                    a.speech_mouth.deadline = 11.0
                    a.speech_mouth.pending.append((9.9, 8.0))
                elif kind != "passive":
                    waiting = key in ("early_prepare", "late_prepare", "pending")
                    if waiting:
                        queued = kind
                        if key == "pending":
                            queued = "sit" if kind == "stand" else "stand"
                        c._queue_action_locked(
                            queued,
                            c.sitstand_policy,
                            now - 0.1,
                        )
                    a.action = {
                        "kind": kind,
                        "state": "running",
                        "command_twist": list(c.twist),
                        "remote_controller": "r",
                        "deadline": 9.0 if key == "expired_action" else 11.0,
                        "started_at": 9.0 if key == "late_prepare" else 9.8,
                        "duration_s": 1.0,
                        "accepted_at": 9.8,
                        "awaiting_model": True if waiting else None,
                    }
                    if key == "ended":
                        a.action["awaiting_model"] = False
                if kind == "speech":
                    a.tick_speech()
                else:
                    a.tick(speech=False)
                ret[name] = {
                    "action": a.action,
                    "source": c.input_source,
                    "generation": c.generation,
                    "twist": c.twist,
                    "mouth": c.mouth,
                    "voice": a.speech_mouth.status(),
                    "release": sorted(a.remote_forward_stopped),
                    "directions": a.remote_directions,
                    "cockpit": a.cockpit_driver,
                    "mode": c.mode,
                    "web_time": c.web_time,
                    "standing": a.standing_since,
                    "pending": c.action_preparation is not None,
                    "fault": c.fault_hold,
                    "error": c.last_error,
                }
    require(not sink.attempts and c.sent == 0, "transport use")
    return {"cases": ret, "freshness": check_age(wire, posture_wire)}


def compare(results):
    baseline, lite = results
    require(
        baseline.keys() == lite.keys()
        and baseline["freshness"] == lite["freshness"] == 18,
        "scope",
    )
    a, b = baseline["cases"], lite["cases"]
    require(a.keys() == b.keys() and len(a) == 360, "cases")
    for name in a:
        require(a[name] == b[name], "different behavior " + name)

    def outcome(group, key):
        return a[f"{group}/{key}/5000/5000"]

    require(outcome("move", "ok")["action"]["state"] == "running", "normal operation")
    for k in (
        "watchdog",
        "fault",
        "no_feedback",
        "expired_grace",
        "bridge",
        "no_imu",
        "stall",
        "unknown_age",
    ):
        require(outcome("move", k)["action"]["state"] == "cancelled", "motion " + k)
    require(outcome("move", "obstacle")["action"]["state"] == "blocked", "avoidance")
    require(
        outcome("speech", "mask_mouth")["mouth"] == 0
        and outcome("speech", "ok")["mouth"] == 8,
        "speech",
    )
    require(outcome("cockpit", "expired_cockpit")["source"] == "web", "cockpit")
    counts = collections.Counter(
        x["action"]["state"] for x in a.values() if x["action"]
    )
    return {
        "cases": len(a),
        "actions": dict(counts),
        "heartbeat": baseline["freshness"],
        "counters": {
            k: v["action"]["state"]
            for k, v in a.items()
            if k.startswith(("move/echo/", "move/rx/"))
        },
    }


def build(dest):
    return _compare_tree(dest, originals())


def _compare_tree(dest, sources):
    """Use the same isolated guard cases on the stock and offline DISARM trees."""
    src = sources.copy()
    dest.mkdir()
    out, pins = [], {}
    for arm in ("full", "lite"):
        if arm == "lite":
            src[ACCESS] = candidate(src[ACCESS])
        path = dest / arm / "python"
        path.mkdir(parents=True)
        for k, content in src.items():
            (path / k).write_bytes(content)
        pins[arm] = inventory(src)
        verify(path, pins[arm])
        worker = (
            "import sys; sys.path.insert(0,sys.argv[1]); from pathlib import Path; "
            "from m2_lease_candidate import exercise; import json; "
            "print(json.dumps(exercise(Path(sys.argv[2])),allow_nan=False))"
        )
        data = subprocess.check_output(
            [
                sys.executable,
                "-I",
                "-B",
                "-c",
                worker,
                str(Path(__file__).resolve().parent),
                str(path.resolve()),
            ],
            timeout=30,
        )
        verify(path, pins[arm])
        out.append(json.loads(data))
        (dest / (arm + ".json")).write_bytes(data)
    require(
        [k for k in pins["full"] if pins["full"][k] != pins["lite"][k]] == [ACCESS],
        "change list",
    )
    report = dict(compare(out), pins=pins, hardware_clearance=False)
    (dest / "report.json").write_text(json.dumps(report, indent=2))
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("output", type=Path)
    r = build(parser.parse_args().output)
    print(json.dumps({k: v for k, v in r.items() if k != "pins"}, indent=2))
