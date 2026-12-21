"""Assemble a single read-only M2C3+lease inventory. No implicit device entry."""

import ast
import http.client
import json
import re
import subprocess
import time
from pathlib import Path

import m2_refusal_preflight as pre
import m2_stock_match as stock

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
PORT = "tcp:55251"
TARGET = "tcp:9527"
GUARD = """import sys,types,json
if not (sys.flags.isolated and sys.flags.no_site and sys.dont_write_bytecode):
    raise SystemExit('isolated Python required')
"""
FILES = (
    "m2_stock_match",
    "m2_router_inventory",
    "m2_refusal_preflight",
    "m2_runtime_inspect",
)


def assemble(report):
    expected = pre.manifest(report)
    if pre.verify(expected)[0] != "M2C3+lease":
        raise ValueError("wrong release")
    text = GUARD
    for name in FILES:
        raw = (HERE / (name + ".py")).read_bytes()
        text += f"module=sys.modules[{name!r}]=types.ModuleType({name!r})\nexec({raw!r},module.__dict__)\n"
    text += "import m2_runtime_inspect as check\n"
    base = (
        text + "print(json.dumps(check.base_observation(),allow_nan=False))\n"
    ).encode()
    host = (
        text
        + f"print(json.dumps(check.inspect({expected!r},{base!r}),allow_nan=False))\n"
    ).encode()
    for program in (base, host):
        compile(program, "<inventory>", "exec")
    return host


def identity():
    reference = ROOT / "runs/m2-dec14-live/multi02/transfer05/deploy.py"
    matches = [
        n.value
        for n in ast.parse(reference.read_text()).body
        if isinstance(n, ast.Assign)
        and any(isinstance(k, ast.Name) and k.id == "adb" for k in n.targets)
    ]
    if len(matches) != 1 or not isinstance(matches[0], ast.List):
        raise ValueError("no reference")
    flags = [ast.literal_eval(e) for e in matches[0].elts[1:]]
    if (
        flags[:3] != ["-P", "5044", "-s"]
        or len(flags) != 4
        or not re.fullmatch("[a-zA-Z0-9]+", flags[3])
    ):
        raise ValueError("unrecognized bench")
    return flags[3]


def status(timeout):
    conn = http.client.HTTPConnection(
        "127.0.0.1", int(PORT.split(":")[1]), timeout=timeout
    )
    try:
        conn.request("GET", "/api/status")
        response = conn.getresponse()
        if response.status != 200:
            raise ValueError("health unavailable")
        raw = response.read(1048577)
        if len(raw) > 1048576:
            raise ValueError("health size")
        return json.loads(raw)
    finally:
        conn.close()


def checked_health(data):
    # Same unload checks as m2_passive_capture.idle. Only export reduced health fields.
    keys = (
        "enabled",
        "arming",
        "mode",
        "fault_hold",
        "feedback_age_ms",
        "voltage_age_ms",
        "raw_mask",
        "imu_ok",
        "mcu_watchdog",
        "servo_voltage_v",
        "servo_alarms",
        "mcu_seq",
        "mcu_calibrating",
        "mcu_servo_debug",
    )
    summary = {k: data.get(k) for k in keys}
    summary.update(
        writes=data.get("mcu_runtime", {}).get("servo_writes"),
        zero_command=data.get("command") == [0, 0, 0],
        no_error=data.get("last_error") == "",
    )
    volts = data.get("servo_voltage_v")
    numeric = lambda v: type(v) in (int, float)
    ok = (
        all(
            data.get(k) is False
            for k in (
                "enabled",
                "arming",
                "fault_hold",
                "mcu_watchdog",
                "mcu_calibrating",
                "mcu_servo_debug",
            )
        )
        and summary["zero_command"]
        and summary["no_error"]
        and data.get("mode") == "shadow"
        and type(summary["writes"]) is int
        and summary["writes"] == 0
        and data.get("imu_ok") is True
        and data.get("raw_mask") == 32767
        and data.get("servo_alarms") == {}
        and numeric(data.get("feedback_age_ms"))
        and 0 <= data["feedback_age_ms"] < 75
        and numeric(data.get("voltage_age_ms"))
        and 0 <= data["voltage_age_ms"] <= 3000
        and type(data.get("mcu_seq")) is int
        and 0 < data["mcu_seq"] < 2**32
        and type(volts) is dict
        and set(volts) == {str(x + y) for x in (10, 20, 30) for y in range(5)}
        and all(numeric(v) and 7.5 <= v <= 8.6 for v in volts.values())
    )
    return summary, ok


def query(*args, timeout, source=None):
    (adb,) = (ROOT / ".tools/unoq-bench-build/data/internal").glob("arduino_adb_*/adb")
    return (
        subprocess.check_output(
            [adb, "-P", "5044", *args],
            input=source,
            timeout=timeout,
            stderr=subprocess.DEVNULL,
        )
        .decode()
        .strip()
    )


def once(folder, script, *, serial, run, read, router_only=False):
    """Fresh directory is the one-shot guard. Never select the first available device."""
    folder.mkdir(mode=0o700)
    start = time.monotonic()

    def save(key, data):
        with (folder / (key + ".json")).open("x") as f:
            json.dump(data, f, allow_nan=False)

    save("once", {"time": time.time(), "script": stock.sha(script)})

    def remaining(limit):
        left = 42 - (time.monotonic() - start)
        if left <= 0:
            raise TimeoutError("inventory budget")
        return min(left, limit)

    def call(*args, source=None):
        return run(*args, timeout=remaining(20 if source else 4), source=source)

    def routes(cleanup=False):
        reader = run if cleanup else call
        text = reader("forward", "--list", **({"timeout": 4} if cleanup else {}))
        return [row.split() for row in text.splitlines() if PORT in row.split()]

    rows = call("devices").splitlines()
    devices = [r.split() for r in rows[1:] if r.strip()]
    ready = bool(
        rows
        and rows[0].strip() == "List of devices attached"
        and devices == [[serial, "device"]]
    )
    save("connection", {"visible": len(devices), "ready": ready})
    target = ("-s", serial)
    if (
        not ready
        or call(*target, "get-serialno") != serial
        or call(*target, "get-state") != "device"
    ):
        raise ValueError("device mismatch")
    if routes():
        raise ValueError("forward already in use")
    owned = False
    route = [[serial, PORT, TARGET]]
    try:
        call(*target, "forward", "--no-rebind", PORT, TARGET)
        owned = True
        if routes() != route:
            raise ValueError("forward mismatch")
        summary, ok = checked_health(read(remaining(3)))
        save("health", summary)
        if not ok:
            raise ValueError("idle health failed")
        output = call(
            *target, "shell", "-T", "python3", "-I", "-B", "-S", "-", source=script
        )
        record = json.loads(output)
        profile = "router-launch" if router_only else "M2C3+lease"
        manifest = "systemd-mainpid-v1" if router_only else stock.LEASE_SLOT_INVENTORY
        if (
            record.get("manifest") != manifest
            or record.get("hardware_clearance") is not False
            or record.get("profile") != profile
        ):
            raise ValueError("inventory mismatch")
        save("inventory", record)
        return record
    except subprocess.TimeoutExpired as exc:
        if "forward" in exc.cmd and "--no-rebind" in exc.cmd:
            owned = routes(True) == route
        raise
    finally:
        if owned:
            if routes(True) != route:
                raise ValueError("route changed during observation")
            run(*target, "forward", "--remove", PORT, timeout=4)
            if routes(True):
                raise ValueError("cleanup unconfirmed")
            save("cleaned", {"removed": True, "elapsed_s": time.monotonic() - start})
