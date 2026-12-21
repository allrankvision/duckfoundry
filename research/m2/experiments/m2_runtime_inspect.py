"""Bounded diagnostics for one known UNO Q release. No application imports or RPC."""

import collections
import csv
import json
import os
import re
import subprocess
from pathlib import Path

import m2_refusal_preflight as pre
import m2_router_inventory as router
import m2_stock_match as stock

RELEASE = Path("/var/lib/arduino-app-cli/releases/xgoduck-ai-0-3-9-unoq")
VENV = RELEASE / ".cache/.venv/lib/python3.13/site-packages"
SYSTEM = Path("/usr/local/lib/python3.13/site-packages")
DOCKER = ("/usr/bin/docker", "--host", "unix:///var/run/docker.sock", "container")
ERRORS = (OSError, ValueError, csv.Error, subprocess.SubprocessError)
LABELS = {"policy50", "voice-motion-le", "voice-motion-lease", "speech-mouth50"}


def require(test, message):
    if not test:
        raise ValueError(message)


def libraries(site):
    """Report disk matches only. An absent parent is not proof of a missing package."""
    try:
        owners = stock.discover(site)
    except ERRORS as exc:
        return {"unverified": type(exc).__name__}
    result = {}
    for pkg, leaves in stock.PINS.items():
        files = {}
        for leaf in (*leaves, *(["utils.py"] if pkg == "app_utils" else [])):
            try:
                data = stock.read(site, f"arduino/{pkg}/{leaf}")
            except ERRORS as exc:
                files[leaf] = type(exc).__name__
            else:
                files[leaf] = stock.sha(data) if data is not None else None
        item = {"files": files, "owners": len(owners[pkg])}
        if len(owners[pkg]) == 1:
            try:
                meta = stock.library(site, pkg, owners[pkg][0])
                require(
                    all(files[k] == v for k, v in meta["modules"].items()), "file drift"
                )
                item["metadata"] = meta
            except ERRORS as exc:
                item["metadata_error"] = type(exc).__name__
        result[pkg] = item
    return result


def base_observation():
    """Only the archived interpreter's base path. No site, user hooks or app code."""
    import sys

    require(
        sys.flags.isolated and sys.flags.no_site and sys.dont_write_bytecode, "flags"
    )
    first = libraries(SYSTEM)
    require(first == libraries(SYSTEM), "package change")
    return {"python": list(sys.version_info[:3]), "system": first}


def entrypoint(argv):
    """Discard all tokens except known script labels. Never report command lines."""
    if len(argv) > 8192 or not argv.endswith(b"\0"):
        return "unknown"
    exe, *args = argv[:-1].split(b"\0")
    if not re.fullmatch(rb"python(?:3(?:\.\d+)?)?", exe.rsplit(b"/", 1)[-1]):
        return "unknown"
    while args and args[0] in (b"-u", b"-B", b"-I", b"-s", b"-E", b"-O", b"-Xutf8"):
        args.pop(0)
    if not args:
        return "unknown"
    return {b"main.py": "main", b"voice_process.py": "voice"}.get(
        args[0].rsplit(b"/", 1)[-1], "unknown"
    )


def processes(instance):
    rows = router.query(*DOCKER, "top", instance[0], "-eo", "pid,comm")
    require(len(rows) <= 8192, "process limit")
    found = [
        r.split()[0]
        for r in rows.splitlines()
        if re.fullmatch(r"\s*[1-9][0-9]{0,8}\s+python(?:3(?:\.\d+)?)?\s*", r)
    ]
    require(
        1 <= len(found) <= 12 and len(set(found)) == len(found), "application scope"
    )
    return sorted(found)


def birth(path):
    # Field 22. The name in parentheses may itself include a closing parenthesis.
    values = (path / "stat").read_bytes().rpartition(b") ")[2].split()
    require(len(values) >= 20 and values[19].isdigit(), "process start")
    return values[19]


def cpu_snapshot(instance):
    ns = router._space(instance[1])
    ids = processes(instance)
    result = []
    for pid in ids:
        root = router.PROC / pid
        require(router._space(pid) == ns, "namespace")
        generation = birth(root)
        with (root / "cmdline").open("rb") as f:
            role = entrypoint(f.read(8193))
        entries = list((root / "task").iterdir())
        require(1 <= len(entries) <= 128, "thread limit")
        counts = collections.Counter()
        seen = {}
        for entry in entries:
            require(entry.name.isdecimal(), "thread")
            seen[entry.name] = birth(entry)
            label = (entry / "comm").read_text().strip()
            if entry.name == pid:
                label = "primary"
            elif label not in LABELS:
                label = "unknown"
            cpus = tuple(sorted(os.sched_getaffinity(int(entry.name))))
            require(cpus and 0 <= cpus[0] <= cpus[-1] < 64, "CPU set")
            counts[label, cpus] += 1
        require(
            seen == {p.name: birth(p) for p in (root / "task").iterdir()}
            and generation == birth(root)
            and ns == router._space(pid),
            "thread turnover",
        )
        result.append(
            {
                "entry": role,
                "threads": [
                    {"name": name, "cpus": list(cpus), "count": n}
                    for (name, cpus), n in sorted(counts.items())
                ],
            }
        )
    require(
        ids == processes(instance) and instance == router._container(),
        "application changed",
    )
    return result


def system_layer(instance, source):
    # No shell. Pass a fixed, isolated script on stdin to the same running instance only.
    raw = subprocess.check_output(
        [
            *DOCKER,
            "exec",
            "-i",
            instance[0],
            "/usr/local/bin/python3",
            "-I",
            "-B",
            "-S",
            "-",
        ],
        input=source,
        timeout=4,
        stderr=subprocess.DEVNULL,
        env={"LC_ALL": "C", "PATH": "/usr/bin:/bin"},
    )
    require(len(raw) <= 32768, "unexpected inspection size")
    data = json.loads(raw)
    require(
        type(data) is dict and set(data) == {"python", "system"},
        "unexpected base response",
    )
    return data


def inspect(expected, source):
    require(pre.verify(expected)[0] == "M2C3+lease", "wrong manifest")
    data = {
        "profile": "M2C3+lease",
        "manifest": stock.LEASE_SLOT_INVENTORY,
        "hardware_clearance": False,
        "loaded_modules_verified": False,
        "router_history_verified": False,
        "link_ids_verified": False,
    }
    problems = set()

    def check(name, fn):
        try:
            return fn()
        except ERRORS as exc:
            problems.add(name)
            return {
                "error": type(exc).__name__,
                "reason": pre.router_failure(exc) if name == "router" else "unverified",
            }

    def finish():
        return dict(data, blockers=sorted(problems))

    data["differences"] = pre.files(RELEASE, expected)
    if data["differences"]:
        problems.add("stock")
        return finish()

    def snapshot():
        return {
            "environment": check(
                "environment", lambda: pre.release_environment(RELEASE)
            ),
            "venv": libraries(VENV),
        }

    local = snapshot()
    data.update(local)

    def transport():
        trace = {}
        value = check(
            "router", lambda: router.inventory(app_pid_space=True, progress=trace)
        )
        return {"result": value, "progress": trace}

    before = transport()
    data["router"] = before

    def app():
        instance = router._container()
        cpu = check("cpu", lambda: cpu_snapshot(instance))
        require(instance == router._container(), "container changed")
        base = check("base", lambda: system_layer(instance, source))
        require(instance == router._container(), "container changed")
        return {"cpu": cpu, "base": base}

    data["application"] = check("application", app)
    after = transport()
    if before != after:
        problems.add("router_changed")
        data["router_after"] = after
    elif (
        before["result"].get("running_file_matches") is not True
        or before["result"].get("explicit_options") is None
    ):
        problems.add("router_unverified")
    if not router.shared_pid_space(before["result"].get("pid_spaces")):
        problems.add("shared_pid_space_unverified")
    new = snapshot()
    diff = pre.files(RELEASE, expected)
    if diff or new != local:
        problems.add("snapshot_changed")
        data["differences_after"] = diff
    problems.update(("loaded_modules_unverified", "history_unverified"))
    return finish()
