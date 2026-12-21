"""Read only systemd's Router configuration and compare its MainPID.

No history, service environment, journal, serial access or Router RPC. No
raw argv, path of an unrecognized program, or post-start command exported.
"""

import hashlib
import json
import os
import re
import stat
import subprocess

import m2_router_inventory as router

ERRORS = (ValueError, OSError, subprocess.SubprocessError)
OBJECT = "/org/freedesktop/systemd1/unit/arduino_2drouter_2eservice"


def program(value):
    if not value:
        return "empty"
    if value == str(router.BINARY):
        return "exact"
    name = value.rsplit("/", 1)[-1]
    if name == router.BINARY.name:
        return "basename"
    if name in ("sh", "bash", "dash"):
        return "shell"
    if name in ("env", "taskset", "nice", "chrt", "sudo", "start-stop-daemon"):
        return "launcher"
    if name in ("socat", "arduino-router-serial"):
        return "serial_helper"
    if "router" in name.lower():
        return "router_variant"
    return "other"


def describe(argv, templates):
    if not argv or any(type(s) is not str or "\0" in s for s in argv):
        raise ValueError("invalid command")
    kind = program(argv[0])
    result = {"program": kind, "template": None, "serial": None}
    if kind not in ("exact", "basename", "router_variant"):
        return result
    if kind == "exact":
        result["template"] = next(
            (name for name, original in templates.items() if original == argv), None
        )
    if "--" in argv or any(a.startswith(("--verbose=", "-v=", "--=")) for a in argv):
        return result
    raw = ("\0".join([str(router.BINARY), *argv[1:]]) + "\0").encode()
    try:
        flags = router.options(raw)
    except ValueError:
        return result
    result["serial"] = {k: v for k, v in flags.items() if k.startswith("--serial-")}
    return result


def bus(raw):
    data = json.loads(raw)
    if not isinstance(data, dict) or data.get("type") != "a(sasbttttuii)":
        raise ValueError("unexpected systemd signature")
    rows = data.get("data")
    if (
        not isinstance(rows, list)
        or len(rows) != 1
        or not isinstance(rows[0], list)
        or len(rows[0]) != 10
    ):
        raise ValueError("ambiguous service")
    path, argv, _, _, _, _, _, pid, _, _ = rows[0]
    if (
        type(path) is not str
        or not isinstance(argv, list)
        or not argv
        or type(pid) is not int
    ):
        raise ValueError("invalid command")
    return path, argv, pid


def configured(templates, pid):
    try:
        raw = router.query(
            "/usr/bin/busctl",
            "--system",
            "--json=short",
            "get-property",
            "org.freedesktop.systemd1",
            OBJECT,
            "org.freedesktop.systemd1.Service",
            "ExecStart",
        )
        path, argv, started = bus(raw)
        return {
            "source": "bus",
            "path": program(path),
            "main_pid_match": str(started) == pid if started > 0 else None,
            "command": describe(argv, templates),
        }, raw
    except ERRORS:
        pass
    # systemctl prints a flattened command. Never reconstruct argv by splitting
    # on spaces. Only identify known renderings, with the weaker origin marked.
    try:
        raw = router.query(
            "/usr/bin/systemctl",
            "show",
            "--no-pager",
            "--property=ExecStart",
            "--value",
            router.UNIT,
        )
        match = re.fullmatch(
            r"\{ path=([^ ;]+) ; argv\[\]=(.*?) ; ignore_errors=(?:yes|no) ; [^{}]*\}",
            raw,
        )
        if not match:
            raise ValueError("ambiguous service")
        template = next(
            (
                k
                for k, cmd in templates.items()
                if match[1] == cmd[0] and " ".join(cmd) == match[2]
            ),
            None,
        )
        return {
            "source": "rendered",
            "path": program(match[1]),
            "template_hint": template,
        }, raw
    except ERRORS:
        return {"source": "unknown"}, None


def small(path):
    with path.open("rb") as stream:
        raw = stream.read(8193)
    if len(raw) > 8192:
        raise ValueError("too long")
    return raw


def process(pid, templates, stamp):
    root = router.PROC / pid
    try:
        birth = small(root / "stat").rpartition(b") ")[2].split()
        if len(birth) < 20 or not birth[19].isdigit():
            raise ValueError("unknown process")
        started = birth[19]
    except PermissionError:
        started = None
    try:
        same = router.stamp((root / "exe").stat()) == stamp
    except PermissionError:
        same = None
    try:
        comm = program(small(root / "comm").decode().rstrip("\n"))
    except ERRORS:
        comm = "unknown"
    raw = None
    command = None
    try:
        raw = small(root / "cmdline")
        if raw.endswith(b"\0"):
            command = describe(raw[:-1].decode().split("\0"), templates)
    except ERRORS:
        pass
    return {"process_name": comm, "command": command, "running_file_matches": same}, (
        started,
        raw,
    )


def inspect(templates):
    unit, pkg = router.identity()
    pid = unit["MainPID"]
    with router.BINARY.open("rb") as f:
        info = os.fstat(f.fileno())
        if not stat.S_ISREG(info.st_mode) or not 0 < info.st_size <= 64 * 1024 * 1024:
            raise ValueError("unexpected router file")
        stamp = router.stamp(info)
        proc = process(pid, templates, stamp)
        config = configured(templates, pid)
        data = f.read(info.st_size)
        if len(data) != info.st_size or router.stamp(os.fstat(f.fileno())) != stamp:
            raise ValueError("unstable file")
        digest = hashlib.sha256(data).hexdigest()
        features = {
            key: key.encode() in data
            for key in (
                "serial-baudrate",
                "serial-max-baudrate",
                "serial-protocol",
                "$/serial/stats",
            )
        }
    spaces = router.pid_spaces(unit)
    if (
        config != configured(templates, pid)
        or proc != process(pid, templates, stamp)
        or stamp != router.stamp(router.BINARY.stat())
        or router.identity() != (unit, pkg)
    ):
        raise ValueError("Router changed")
    observed = proc[0]
    command = observed["command"]
    start_matches = None
    if config[0]["source"] == "bus" and proc[1][1] is not None:
        _, args, _ = bus(config[1])
        start_matches = ("\0".join(args) + "\0").encode() == proc[1][1]
    verified = (
        observed["running_file_matches"] is True
        and proc[1][0] is not None
        and command is not None
        and command["program"] == "exact"
        and command["serial"] is not None
    )
    return {
        "package": pkg.split("|")[1],
        "disk_sha256": digest,
        "disk_strings": features,
        "argv_matches_service": start_matches,
        "service": config[0],
        "running": observed,
        "pid_spaces": spaces,
        "runtime_serial": command["serial"] if verified else None,
        "negotiated_rate": None,
        "history_verified": False,
        "hardware_clearance": False,
    }
