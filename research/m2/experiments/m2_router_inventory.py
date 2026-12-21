"""Bounded, read-only Linux inventory. No Router RPC, device ports or ADB.
Run with python3 -I -B -S on the target only with separate authorization.
"""

import hashlib
import json
import os
import re
import stat
import subprocess
from pathlib import Path

BINARY = Path("/usr/bin/arduino-router")
UNIT = "arduino-router.service"
PROPERTIES = (
    "ActiveState",
    "SubState",
    "MainPID",
    "InvocationID",
    "ExecMainStartTimestampMonotonic",
)
FLAGS = {
    "--serial-baudrate": ("-b", r"[0-9]{1,8}"),
    "--serial-max-baudrate": (None, r"[0-9]{1,8}"),
    "--serial-port": ("-p", r"/dev/tty[A-Za-z0-9]{1,24}"),
    "--serial-protocol": (None, r"raw|auto|reliable"),
    "--unix-port": ("-u", r"/(?:var/)?run/arduino-router\.sock"),
}


def query(*command):
    return subprocess.check_output(
        command,
        timeout=1,
        stderr=subprocess.DEVNULL,
        env={"LC_ALL": "C", "PATH": "/usr/bin:/bin"},
        text=True,
    ).strip()


def identity(progress=None):
    if progress is not None:
        progress["stage"] = "service"
    output = query(
        "/usr/bin/systemctl",
        "show",
        "--no-pager",
        "--property=" + ",".join(PROPERTIES),
        UNIT,
    )
    fields = dict(row.split("=", 1) for row in output.splitlines() if "=" in row)
    if progress is not None:
        progress.update(running=fields.get("SubState") == "running",
                        missing=[k for k in PROPERTIES if not fields.get(k)])
    if (
        len(output.splitlines()) != len(PROPERTIES)
        or fields.keys() != set(PROPERTIES)
        or fields["ActiveState"] != "active"
        or fields["SubState"] != "running"
        or not re.fullmatch("[1-9][0-9]{0,8}", fields["MainPID"])
        or not re.fullmatch("[a-f0-9]{32}", fields["InvocationID"])
        or not int(fields["InvocationID"], 16)
        or not re.fullmatch("[1-9][0-9]*", fields["ExecMainStartTimestampMonotonic"])
    ):
        raise ValueError("inactive or unidentified Router")
    if progress is not None:
        progress["stage"] = "package"
    pkg = query(
        "/usr/bin/dpkg-query",
        "-W",
        "-f=${Status}|${Version}|${Architecture}",
        "arduino-router",
    )
    if not re.fullmatch(
        r"(?:install|hold) ok installed\|[A-Za-z0-9.+:~-]{1,96}\|[a-z0-9-]{1,24}", pkg
    ):
        raise ValueError("unidentified package")
    return fields, pkg


def options(cmdline):
    if not cmdline.endswith(b"\0") or len(cmdline) > 8192:
        raise ValueError("partial argv")
    exe, *args = cmdline[:-1].decode().split("\0")
    if exe != str(BINARY):
        raise ValueError("unexpected Router program")
    result = {}
    while args:
        name, sep, value = args.pop(0).partition("=")
        if name == "--":
            break
        if name in ("-v", "--verbose"):
            continue
        if name in ("--after-ready", "--monitor-port", "-m", "--listen-port", "-l"):
            if not sep:
                if not args:
                    raise ValueError("missing Router argument")
                value = args.pop(0)
            if name in ("--listen-port", "-l"):
                if "--listen-port" in result:
                    raise ValueError("ambiguous Router option")
                # Never expose the listener address or a post-start command.
                result["--listen-port"] = bool(value)
            continue
        for key, (alias, pattern) in FLAGS.items():
            if name not in (key, alias):
                continue
            if not sep and args:
                value = args.pop(0)
            if key in result or not re.fullmatch(pattern, value):
                raise ValueError("ambiguous Router option")
            result[key] = value
            break
        else:
            raise ValueError("unrecognized Router arguments")
    return result


def stamp(st):
    return (st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns, st.st_ctime_ns)


PROC = Path("/proc")


# Necessary clues for our pinned 471d48f overlay only. Never probe a socket
# or read service environment variables to turn these into positive proof.
HISTORY_MARKERS = (
    "$/serial/stats", "m2_pair_v1", "m2_ack_v2",
    "M2_LOCAL_LINK_STATS", "M2_LOCAL_ACK_TIMING", "M2_LOCAL_ACK_HISTORY",
)


def history_screen(same, args, markers):
    missing = [k for k in HISTORY_MARKERS if not markers[k]]
    conflicts = []
    rates = None
    if args is not None:
        if args.get("--listen-port"):
            conflicts.append("tcp_listener")
        if "--serial-port" not in args:
            conflicts.append("no_serial_port")
        if args.get("--serial-protocol") == "raw":
            conflicts.append("raw_protocol")
        base = args.get("--serial-baudrate", "115200")
        limit = args.get("--serial-max-baudrate", "2000000")
        # The flag parser may interpret a leading zero as octal.
        if all(re.fullmatch(r"0|[1-9][0-9]*", v) for v in (base, limit)):
            rates = [r for r in (1000000, 2000000) if int(base) < r <= int(limit)]
            if not rates:
                conflicts.append("no_m2_fast_rate")
    if same is not True or args is None:
        status = "unverified_process"
    elif conflicts:
        status = "option_conflict"
    elif missing:
        status = "missing_disk_markers"
    elif rates is None:
        status = "ambiguous_rate_flags"
    else:
        status = "runtime_header_required"
    return {
        "profile": "471d48f_m2_ack_v2",
        "status": status,
        "missing_disk_markers": missing,
        "option_conflicts": conflicts,
        "fast_rates_within_limits": rates,
    }


# The exact Compose service from the 2026-12-07 UNO Q release. Do not list
# containers, inspect their environment, or enter a process namespace.
APP_CONTAINER = "var-lib-arduino-app-cli-releases-xgoduck-ai-0-3-9-unoq-main-1"


def _container():
    fields = query(
        "/usr/bin/docker", "--host", "unix:///var/run/docker.sock",
        "container", "inspect", "--format",
        "{{.Id}} {{.State.Status}} {{.State.Pid}} {{.RestartCount}} {{.State.StartedAt}}",
        APP_CONTAINER,
    )
    match = re.fullmatch(
        r"([0-9a-f]{64}) running ([1-9][0-9]{0,8}) ([0-9]{1,10}) "
        r"([0-9T:.+Z-]{19,40})", fields
    )
    if not match:
        raise ValueError("unknown application instance")
    return match.groups()


def _space(pid):
    entry = (PROC / pid / "ns" / "pid").stat()
    return entry.st_dev, entry.st_ino


def pid_spaces(unit):
    """One bounded host observation. Compare only live kernel namespace handles."""
    try:
        instance = _container()
        keys = ("self", unit["MainPID"], instance[1])
        first = tuple(map(_space, keys))
        if _container() != instance or tuple(map(_space, keys)) != first:
            return {"status": "changed"}
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        return {"status": "unknown", "error": type(exc).__name__}
    observer, router, app = first
    return {
        "status": "same" if router == app else "different",
        "observer_matches_router": observer == router,
        "observer_matches_app": observer == app,
        "instance_sha256": hashlib.sha256(repr((instance, first)).encode()).hexdigest(),
    }


def shared_pid_space(spaces):
    """Only a full three-way snapshot permits application-side PID comparison."""
    return (
        isinstance(spaces, dict)
        and spaces.get("status") == "same"
        and spaces.get("observer_matches_router") is True
        and spaces.get("observer_matches_app") is True
        and isinstance(spaces.get("instance_sha256"), str)
        and re.fullmatch("[0-9a-f]{64}", spaces["instance_sha256"]) is not None
    )


def inventory(*, app_pid_space=False, progress=None):
    # Keep partial, whitelisted diagnostics separate from verified identity.
    unit, pkg = identity(progress)
    if progress is not None:
        progress.update(stage="binary", version=pkg.split("|")[1])
    proc = PROC / unit["MainPID"]
    with BINARY.open("rb") as stream:
        info = os.fstat(stream.fileno())
        if not stat.S_ISREG(info.st_mode) or not 0 < info.st_size <= 64 * 1024 * 1024:
            raise ValueError("invalid Router binary")
        digest = hashlib.sha256()
        tail = b""
        markers = {
            k: False
            for k in (
                "$/version",
                *HISTORY_MARKERS,
                "rx_data_frames",
                "tx_acked_frames",
            )
        }
        for _ in range((info.st_size + 65535) // 65536):
            part = stream.read(65536)
            digest.update(part)
            block = tail + part
            for k in markers:
                markers[k] |= k.encode() in block
            tail = block[-32:]
        if stream.tell() != info.st_size or stamp(os.fstat(stream.fileno())) != stamp(
            info
        ):
            raise ValueError("binary changed")
    if progress is not None:
        progress.update(stage="process", disk_strings=markers, sha256=digest.hexdigest())
    try:
        same = stamp((proc / "exe").stat()) == stamp(info)
    except PermissionError:
        same = None
    if same is False:
        raise ValueError("running executable differs")
    if progress is not None:
        progress.update(stage="arguments", running_file_matches=same)
    try:
        with (proc / "cmdline").open("rb") as command:
            raw = command.read(8193)
        if progress is not None:
            progress["known_program_name"] = raw.partition(b"\0")[0].split(b"/")[-1] == BINARY.name.encode()
        args = options(raw)
    except PermissionError:
        args = None
    if progress is not None:
        progress["stage"] = "recheck"
    if same and stamp((proc / "exe").stat()) != stamp(info):
        raise ValueError("running executable changed")
    spaces = pid_spaces(unit) if app_pid_space else None
    if stamp(BINARY.stat()) != stamp(info) or identity() != (unit, pkg):
        raise ValueError("Router changed")
    if progress is not None:
        progress["stage"] = "complete"
    _, version, arch = pkg.split("|")
    return {
        "version": version,
        "architecture": arch,
        "unit": unit,
        **({"pid_spaces": spaces} if app_pid_space else {}),
        "sha256": digest.hexdigest(),
        "running_file_matches": same,
        "explicit_options": args,
        "disk_strings": markers,
        "history_screen": history_screen(same, args, markers),
        "negotiated_rate": None,
        "stats_available": None,
        "segment_timing": None,
        "history_header_available": None,
    }


if __name__ == "__main__":
    print(json.dumps(inventory(), sort_keys=True))
