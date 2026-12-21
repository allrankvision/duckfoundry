"""Read-only stock comparison for the M2R1, M2L1, M2Q1, M2X1, M2J1, M2J2 and M2C3 DISARM rehearsal.

Use explicit absolute snapshot paths. No device transport, service changes or
imports from inspected directories. Router observation requires separate opt-in.
"""

import argparse
import csv
import json
import re
import subprocess
from pathlib import Path

if __package__:
    from . import m2_stock_match as stock
else:
    import m2_stock_match as stock


def manifest(report):
    # The packer writes a progress line before its JSON result.
    data = report.strip()
    if data.startswith("Packed "):
        data = data.split("\n", 1)[-1]
    expected = json.loads(data)
    expected = expected.get("expected_inventory", expected)
    verify(expected)
    return expected


def verify(expected):
    raw = json.dumps(expected, sort_keys=True, separators=(",", ":")).encode()
    digest = stock.sha(raw)
    if digest == stock.LEASE_SLOT_INVENTORY:
        return "M2C3+lease", digest
    if digest == stock.SLOT_INVENTORY:
        return "M2C3", digest
    if digest == stock.FIRST_INVENTORY:
        return "M2J2", digest
    if digest == stock.BUDGET_INVENTORY:
        return "M2J1", digest
    if digest == stock.RX_INVENTORY:
        return "M2X1", digest
    if digest == stock.QUERY_INVENTORY:
        return "M2Q1", digest
    if digest == stock.LINK_INVENTORY:
        return "M2L1", digest
    if digest == stock.REFUSAL_INVENTORY:
        return "M2R1", digest
    raise ValueError("expected the M2R1, M2L1, M2Q1, M2X1, M2J1, M2J2 or M2C3 stock inventory")


def files(root, expected):
    """Report all differences while keeping unreadable paths distinct from absences."""
    verify(expected)
    diff = {}
    regular = expected["regular"]
    for name in sorted([*regular, *expected["absent"]]):
        try:
            data = stock.read(root, name, 16 * 1024**2)
        except (ValueError, OSError) as exc:
            diff[name] = "unverified:" + type(exc).__name__
            continue
        if name not in regular:
            if data is not None:
                diff[name] = "unexpected"
        elif data is None:
            diff[name] = "missing"
        elif stock.sha(data) != regular[name]:
            diff[name] = "modified"
    return diff


def release_environment(root):
    """Inspect cache hints without importing the venv or guessing a container path."""
    cfg = stock.read(root, ".cache/.venv/pyvenv.cfg", 16384)
    template = stock.read(root, ".cache/app-compose.tmpl.yaml")
    if not cfg or not template:
        raise ValueError("missing release environment")

    def field(key, pattern):
        rows = re.findall(rb"(?mi)^" + key + rb"[ \t]*=[ \t]*([^\r\n]*)", cfg)
        if len(rows) != 1 or not re.fullmatch(pattern, rows[0]):
            raise ValueError("ambiguous venv metadata")
        return rows[0].decode("ascii")

    version = field(b"version_info", rb"3\.[0-9]{1,2}\.[0-9]{1,3}")
    inherit = field(b"include-system-site-packages", rb"true|false")
    tags = re.findall(
        rb"(?m)^[ \t]*image:[ \t]+ghcr\.io/arduino/app-bricks/python-apps-base:"
        rb"([0-9]+\.[0-9]+\.[0-9]+)[ \t]*\r?$", template
    )
    site = ".cache/.venv/lib/python" + version.rsplit(".", 1)[0] + "/site-packages/arduino/"
    modules = {}
    for package, pins in stock.PINS.items():
        for leaf, expected in pins.items():
            name = package + "/" + leaf
            try:
                data = stock.read(root, site + name)
            except (ValueError, OSError) as exc:
                status = "unverified:" + type(exc).__name__
            else:
                status = "absent" if data is None else (
                    "matches" if stock.sha(data) == expected else "different"
                )
            modules[name] = status
    return {
        "python": version,
        "inherits_system_packages": inherit == "true",
        "template_base_tag": tags[0].decode("ascii") if len(tags) == 1 else None,
        "template_sha256": stock.sha(template),
        "venv_sha256": stock.sha(cfg),
        "venv_modules": modules,
    }


def router_failure(exc):
    """Only report predefined categories, never argv, subprocess output or paths."""
    if isinstance(exc, subprocess.TimeoutExpired):
        return "timeout"
    if isinstance(exc, PermissionError):
        return "permission"
    if not isinstance(exc, ValueError) or len(exc.args) != 1 or type(exc.args[0]) is not str:
        return "unknown"
    return {
        "inactive or unidentified Router": "service_identity",
        "unidentified package": "package_identity",
        "partial argv": "arguments_truncated",
        "unexpected Router program": "unexpected_program",
        "missing Router argument": "arguments_missing",
        "ambiguous Router option": "arguments_ambiguous",
        "unrecognized Router arguments": "arguments_unknown",
        "invalid Router binary": "binary_invalid",
        "binary changed": "binary_changed",
        "running executable differs": "process_mismatch",
        "running executable changed": "process_changed",
        "Router changed": "identity_changed",
    }.get(exc.args[0], "unknown")


def observe(root, expected, site, app_dist, bridge_dist, *, router=None):
    candidate, digest = verify(expected)
    blockers = set()
    router_errors = {}

    def sample_router(when):
        if router is None:
            return None
        try:
            return router()
        except (ValueError, OSError, RuntimeError, subprocess.SubprocessError) as exc:
            blockers.add("router:" + type(exc).__name__)
            router_errors[when] = router_failure(exc)
            return None

    def snapshot():
        diff = files(root, expected)
        if diff:
            blockers.add("stock")
        libraries = {}
        if site is None:
            # Neither cache settings nor a template tag establish package ownership.
            blockers.update(("app_utils", "router_bridge"))
            try:
                env = release_environment(root)
            except (ValueError, OSError) as exc:
                env = {"unverified": type(exc).__name__}
                blockers.add("release_environment")
            return {
                "differences": diff,
                "libraries": libraries,
                "release_environment": env,
            }
        auto = app_dist is None and bridge_dist is None
        if auto:
            try:
                owners = stock.discover(site)
            except (ValueError, OSError, csv.Error) as exc:
                blockers.update(("app_utils", "router_bridge"))
                return {
                    "differences": diff,
                    "libraries": {},
                    "metadata_error": type(exc).__name__,
                }
        for package, dist in (("app_utils", app_dist), ("router_bridge", bridge_dist)):
            if auto:
                if len(owners[package]) != 1:
                    blockers.add(package)
                    libraries[package] = {"claimants": len(owners[package])}
                    if not owners[package]:
                        # Files can exist without local distribution metadata. This
                        # never establishes ownership or the runtime import path.
                        matches = {}
                        for leaf, pin in stock.PINS[package].items():
                            try:
                                data = stock.read(site, f"arduino/{package}/{leaf}")
                            except (OSError, ValueError):
                                matches[leaf] = "unverified"
                            else:
                                matches[leaf] = "absent" if data is None else (
                                    "matches" if stock.sha(data) == pin else "different"
                                )
                        libraries[package]["unclaimed_files"] = matches
                    continue
                dist = owners[package][0]
            try:
                row = stock.library(site, package, dist)
            except (ValueError, OSError, csv.Error) as exc:
                row = {"unverified": type(exc).__name__}
                blockers.add(package)
            else:
                if (row["differing"] or row["bridge_version_matches"] is False
                        or row.get("record_conflicts")):
                    blockers.add(package)
            libraries[package] = row
        return {"differences": diff, "libraries": libraries}

    before = sample_router("before")
    first = snapshot()
    second = snapshot()
    after = sample_router("after")
    if first != second:
        blockers.add("snapshot_changed")
    if before != after:
        blockers.add("router_changed")
    if not before or before.get("running_file_matches") is not True:
        blockers.add("router_process_unverified")
    if not before or before.get("explicit_options") is None:
        blockers.add("router_arguments_unverified")
    # Inventory consistency and runtime history are independent questions.
    # Never promote either copy if the process changed between observations.
    history_status = "unverified_process"
    if before and before == after and before.get("running_file_matches") is True and before.get("explicit_options") is not None:
        history_status = before.get("history_screen", {}).get("status", "not_screened")
    details = {}
    if any(item and "pid_spaces" in item for item in (before, after)):
        spaces = before["pid_spaces"] if before == after else {"status": "changed"}
        details["app_router_pid_spaces"] = spaces
        if __package__:
            from .m2_router_inventory import shared_pid_space
        else:
            from m2_router_inventory import shared_pid_space
        if isinstance(spaces, dict) and spaces.get("status") == "different":
            blockers.add("separate_pid_spaces")
        elif not shared_pid_space(spaces):
            blockers.add("shared_pid_space_unverified")
    return {
        **details,
        **({"router_errors": router_errors} if router_errors else {}),
        "router_history_screen": history_status,
        "router_history_verified": False,
        "candidate": candidate,
        "stock_manifest": digest,
        "regular": len(expected["regular"]),
        "absent": len(expected["absent"]),
        "first": first,
        "second": second if second != first else None,
        "router": before,
        "router_after": after if before != after else None,
        "blockers": sorted(blockers),
        "loaded_modules_verified": False,
        "link_ids_verified": False,
        "hardware_clearance": False,
    }


def main(pinned=None):
    cli = argparse.ArgumentParser(description=__doc__)
    if pinned is None:
        cli.add_argument("manifest", type=Path)
    cli.add_argument("release", type=Path)
    cli.add_argument("site", nargs="?", type=Path)
    cli.add_argument("app_dist", nargs="?")
    cli.add_argument("bridge_dist", nargs="?")
    cli.add_argument("--release-env", action="store_true",
                     help="Read cache hints only, leaving library checks unresolved")
    cli.add_argument(
        "--router",
        action="store_true",
        help="Also observe local Linux Router before and after the comparison",
    )
    cli.add_argument(
        "--app-pid-space", action="store_true",
        help="With --router, compare the fixed UNO Q application container and Router PID namespaces",
    )
    cli.add_argument("--discover", action="store_true",
                     help="Find Arduino RECORD claims under one explicit site directory")
    args = cli.parse_args()
    if args.app_pid_space and not args.router:
        cli.error("--app-pid-space requires --router")
    supplied = (args.site, args.app_dist, args.bridge_dist)
    if args.discover:
        if args.release_env or not args.site or args.app_dist or args.bridge_dist:
            cli.error("--discover needs one site and no distribution names")
    elif (args.release_env and any(supplied)) or (not args.release_env and not all(supplied)):
        cli.error("supply site and both distributions, or --release-env alone")
    expected = manifest(args.manifest.read_text() if pinned is None else pinned)
    router = None
    if args.router:
        if __package__:
            from .m2_router_inventory import inventory
        else:
            from m2_router_inventory import inventory

        def router():
            return inventory(app_pid_space=args.app_pid_space)

    result = observe(
        args.release,
        expected,
        args.site,
        args.app_dist,
        args.bridge_dist,
        router=router,
    )
    print(json.dumps(result, sort_keys=True, indent=2))
    return int(bool(result["blockers"]))


if __name__ == "__main__":
    raise SystemExit(main())
