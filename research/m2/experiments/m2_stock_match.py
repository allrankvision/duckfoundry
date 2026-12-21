"""Read only named files in explicit snapshots. Never import the inspected code.

This records disk evidence only. No device transport, service discovery,
activation, deployment, or inference about loaded Python modules.
"""

import base64
import csv
import hashlib
import io
import json
import os
import re
import stat
from email.parser import BytesHeaderParser
from pathlib import Path

INVENTORY = "abb2974efa2ee5eac67470aac3e669faa71eec6ce3cc7888fd4bec30b0461bdc"
LEASE_SLOT_INVENTORY = "06a4c5b74901e729184ba7af5f0c2697697fadecb41f20e9e3848cbb132aefbf"
SLOT_INVENTORY = "49bfa6d3a67c8c29a5668d4404f7fa5a74f90300d63b4a54fe78b95963cd0937"
FIRST_INVENTORY = "1045292f9c088100b08e06af3aa384876474a954eea73b62c6f69a215bf1b0d5"
BUDGET_INVENTORY = "6e1eae5f0bbab584f9974447b68b6590ff1624535baa8f27993c7f1cb2d5d590"
RX_INVENTORY = "01ad7f891e0f9c9401c2e04aeb5824625a86ae60824d29489b58612523c32460"
QUERY_INVENTORY = "44a35a2f93b5919c8d33b57d9f5ba906d0b2553cdc1832bce3117b6ccda51597"
LINK_INVENTORY = "b6154cb38f7e5888a83d821c747a9694b4127f17add2e340756b1952e5c7f2ba"
REFUSAL_INVENTORY = "0667c973f52ebb94dcae6ff255140719eace5c130b4fcbe34317f92acbe0e648"
STAGE_INVENTORY = "3a62bd1f69d333add108d5850ca0c61886f71f988ece85805a5650b8edbf57b4"
SEGMENT_INVENTORY = "385009b57f41461e31fb387a02a3148d17c2cce7c6da2dcaeb0ea702433796c1"
# app-bricks-py 95c43a8 and arduino-router-bridge 0.5.0 wheel b7d280d2.
PINS = {
    "app_utils": {
        "app.py": "7edef1c13a537959c13af03614558a58d00d1a2328a9b036b8c7470ed8d31b3b",
        "peripheral_registry.py": "8515ffe4808ef10d4fdd5a94e378d09d4a691c0a6244dd76bef62d929f77852b",
        "logger.py": "fe95681c17828c42cd4968e6ee137be0a9583b2defc731063d914a076c7feaac",
    },
    "router_bridge": {
        "__init__.py": "cd61defd58eab7dfe580893f06fa0a389d032d4714af1e0be05f2aafbc72e9e1",
        "bridge.py": "fa426afc197255b3e4966771dbb943ef8461961ad55f9b781d83099b07915fcc",
        "connection.py": "4802a88710758f4ba6fd736e2919070191598e803c19a3c530fd6f3ce7125927",
        "dispatch.py": "a1ab411d1a3ff40db681e018bb400394a1f15744bbf093d04bdfc89d0bff87b7",
        "pending.py": "6aa09a2abfb1790f3a655b0729ab532351b56f9ff5e7ee03d27d69806a864485",
        "protocol.py": "b7894d5b88d656f7652c1445ffb697e36743eee8013a23774c2ae8f4e5f6de4e",
        "transport.py": "8fdf6eff2453c2cb00e40c549907c73fb4013155661c2d074347c6622b81a08f",
    },
}


def sha(data):
    return hashlib.sha256(data).hexdigest()


def directory(root):
    """Caller closes the directory handle. Reject links in every component."""
    root = Path(root)
    if not root.is_absolute() or ".." in root.parts:
        raise ValueError("invalid snapshot path")
    flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_DIRECTORY
    parent = os.open("/", flags)
    try:
        for part in root.parts[1:]:
            child = os.open(part, flags, dir_fd=parent)
            os.close(parent)
            parent = child
        return parent
    except BaseException:
        os.close(parent)
        raise


def read(root, name, limit=1048576):
    """Return None only for a missing leaf under fully traversed directories."""
    if any(x in ("", ".", "..") for x in name.split("/")):
        raise ValueError("invalid snapshot path")
    *dirs, leaf = name.split("/")
    flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
    parent = directory(Path(root).joinpath(*dirs))
    try:
        def status():
            return os.stat(leaf, dir_fd=parent, follow_symlinks=False)

        try:
            before = status()
        except FileNotFoundError:
            return None
        if (
            not stat.S_ISREG(before.st_mode)
            or before.st_nlink != 1
            or before.st_size > limit
        ):
            raise ValueError("not a bounded single regular file: " + name)

        def identity(info):
            return (
                info.st_dev,
                info.st_ino,
                info.st_size,
                info.st_mode,
                info.st_nlink,
                info.st_mtime_ns,
                info.st_ctime_ns,
            )

        with os.fdopen(os.open(leaf, flags, dir_fd=parent), "rb") as f:
            original = identity(before)
            if identity(os.fstat(f.fileno())) != original:
                raise ValueError("changed before read: " + name)
            data = f.read(before.st_size + 1)
            if (
                len(data) != before.st_size
                or identity(os.fstat(f.fileno())) != original
                or identity(status()) != original
            ):
                raise ValueError("changed during read: " + name)
            return data
    finally:
        os.close(parent)


def inventory_pin(segments, with_stages, *, include_lease=False):
    if type(include_lease) is not bool or (include_lease and with_stages != "slot"):
        raise ValueError("incompatible lease inventory")
    if (
        type(segments) is not bool
        or (
            type(with_stages) is not bool
            and not (
                type(with_stages) is str and with_stages in ("refusal", "link", "query", "rx", "budget", "first", "slot")
            )
        )
        or (with_stages and not segments)
    ):
        raise ValueError("incompatible inventory variant")
    if with_stages == "slot":
        return LEASE_SLOT_INVENTORY if include_lease else SLOT_INVENTORY
    if with_stages == "first":
        return FIRST_INVENTORY
    if with_stages == "budget":
        return BUDGET_INVENTORY
    if with_stages == "rx":
        return RX_INVENTORY
    if with_stages == "query":
        return QUERY_INVENTORY
    if with_stages == "link":
        return LINK_INVENTORY
    if with_stages == "refusal":
        return REFUSAL_INVENTORY
    if with_stages:
        return STAGE_INVENTORY
    return SEGMENT_INVENTORY if segments else INVENTORY


def release(root, expected, *, segments=False, with_stages=False, include_lease=False):
    if sha(json.dumps(expected, sort_keys=True, separators=(",", ":")).encode()) != (
        inventory_pin(segments, with_stages, include_lease=include_lease)
    ):
        raise ValueError("unrecognized release inventory")
    report = {}
    for k in sorted([*expected["regular"], *expected["absent"]]):
        data = read(root, k, 16 * 1024**2)
        if data is None:
            report[k] = {"kind": "absent", "parents_verified": True}
        else:
            report[k] = {
                "kind": "regular",
                "parents_verified": True,
                "links": 1,
                "sha256": sha(data),
            }
    return report


def records(data):
    if not data:
        raise ValueError("missing RECORD")
    for row in csv.reader(io.StringIO(data.decode("utf8")), strict=True):
        if len(row) != 3 or not row[0]:
            raise ValueError("invalid RECORD entry")
        yield row


def discover(site):
    """Identify Arduino RECORD claimants in one explicit site, never import it."""
    fd = directory(site)
    names = []
    try:
        with os.scandir(fd) as entries:
            for index, entry in enumerate(entries):
                if index >= 16384:
                    raise ValueError("site inventory too large")
                name = entry.name
                if name.lower().startswith("arduino") and name.endswith(".dist-info"):
                    if len(names) >= 64 or not entry.is_dir(follow_symlinks=False):
                        raise ValueError("unverified Arduino metadata")
                    names.append(name)
    finally:
        os.close(fd)
    owners = {k: [] for k in PINS}
    keys = {f"arduino/{pkg}/{leaf}": pkg for pkg in PINS for leaf in PINS[pkg]}
    remaining = 16 * 1024**2
    for name in sorted(names):
        data = read(site, name + "/RECORD", min(4194304, remaining))
        claims = {keys[path] for path, _, _ in records(data) if path in keys}
        remaining -= len(data)
        for pkg in claims:
            owners[pkg].append(name)
    return owners


def library(root, package, dist_info):
    """Compare one explicit metadata directory and the referenced source subset."""
    if not re.fullmatch(
        r"arduino[_a-zA-Z0-9.]+-[0-9][a-zA-Z0-9.+!_-]*\.dist-info", dist_info
    ):
        raise ValueError("invalid distribution directory")
    meta = read(root, dist_info + "/METADATA")
    record = read(root, dist_info + "/RECORD", 4194304)
    if not meta or not record:
        raise ValueError("missing distribution metadata")
    headers = BytesHeaderParser().parsebytes(meta)

    def field(key):
        values = headers.get_all(key, [])
        if len(values) != 1 or not re.fullmatch(r"[A-Za-z0-9_+.!-]{1,100}", values[0]):
            raise ValueError("ambiguous metadata " + key)
        return values[0]

    name = field("Name")
    version = field("Version")
    normalized = re.sub(r"[-_.]+", "_", name.lower())
    if dist_info != f"{normalized}-{version}.dist-info" or not normalized.startswith(
        "arduino_"
    ):
        raise ValueError("metadata directory mismatch")
    if package == "router_bridge" and normalized != "arduino_router_bridge":
        raise ValueError("wrong bridge distribution")
    rows = {}
    for path, digest, size in records(record):
        if path.startswith("arduino/" + package + "/"):
            if path in rows:
                raise ValueError("duplicate module claim")
            rows[path] = (digest, size)
    observed = {}
    conflicts = []
    incomplete = []
    for leaf in PINS[package]:
        key = f"arduino/{package}/{leaf}"
        if key not in rows:
            raise ValueError("missing module claim")
        digest, size = rows[key]
        data = read(root, key)
        if data is None:
            raise ValueError("missing module: " + key)
        observed[leaf] = sha(data)
        actual = (
            base64.urlsafe_b64encode(hashlib.sha256(data).digest())
            .rstrip(b"=")
            .decode()
        )
        if (digest and digest != "sha256=" + actual) or (
            size and size != str(len(data))
        ):
            conflicts.append(leaf)
        if not digest or not size:
            incomplete.append(leaf)
    return {
        "name": name,
        "version": version,
        "modules": observed,
        "record_sha256": sha(record),
        "record_conflicts": conflicts,
        "record_incomplete": incomplete,
        "differing": [k for k, v in observed.items() if v != PINS[package][k]],
        "bridge_version_matches": version == "0.5.0"
        if package == "router_bridge"
        else None,
        "loaded_version_verified": False,
        "hardware_clearance": False,
    }
