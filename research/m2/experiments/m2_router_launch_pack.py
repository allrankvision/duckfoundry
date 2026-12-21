"""Assemble the targeted Router probe offline. No transport or launch shortcut."""

import hashlib
import shlex
from pathlib import Path

import m2_runtime_batch as batch

BASE = (
    batch.ROOT
    / "runs/m2-goal-p0router-20261220/arduino-router-0.11.0/debian/arduino-router"
)
PINS = {
    "base": (
        "usr/lib/systemd/system/arduino-router.service",
        "0cd1f638e3a4013494ffd1043a8f12fc83032234e588322912291b6ef9245d17",
    ),
    "imola": (
        "var/lib/arduino-router/config/10-imola.conf",
        "b94641327302c1795545c83ad2be1aa4fe7dcc7e84630fa8b7106cfddde72430",
    ),
    "monza": (
        "var/lib/arduino-router/config/10-monza.conf",
        "b162b2e0dfe824725f05aad5a9dde9367ed5d9674e22ed4480c68d25d57381c7",
    ),
}


def templates():
    result = {}
    for key, (filename, digest) in PINS.items():
        raw = (BASE / filename).read_bytes()
        if hashlib.sha256(raw).hexdigest() != digest:
            raise ValueError("unit template mismatch")
        (cmd,) = [
            s[10:] for s in raw.decode().splitlines() if s.startswith("ExecStart=/")
        ]
        result[key] = shlex.split(cmd)
    return result


def assemble():
    text = batch.GUARD
    for name in ("m2_router_inventory", "m2_router_launch"):
        raw = Path(__file__).with_name(name + ".py").read_bytes()
        text += f"module=sys.modules[{name!r}]=types.ModuleType({name!r})\nexec({raw!r},module.__dict__)\n"
    text += f"""import m2_router_launch as launch
try:
    observation=launch.inspect({templates()!r})
except launch.ERRORS as exc:
    observation={{"error":type(exc).__name__,"hardware_clearance":False}}
observation.update(profile="router-launch",manifest="systemd-mainpid-v1")
print(json.dumps(observation,allow_nan=False))
"""
    compile(text, "<router-launch>", "exec")
    return text.encode()
