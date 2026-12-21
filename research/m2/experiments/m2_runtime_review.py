"""Join one captured inventory with a local, source-pinned C3 stop rehearsal."""

import argparse
import json
from pathlib import Path

import m2_router_inventory as router
import m2_stock_match as stock
from m2_restore_audit import require
from verify_m2_app import BRICKS_0131


def match(layer, key, pins, version):
    row = layer.get(key, {})
    meta = row.get("metadata", {})
    return (
        row.get("owners") == 1
        and row.get("files") == pins
        and meta.get("version") == version
        and meta.get("record_conflicts") == []
        and meta.get("record_incomplete") == []
        and meta.get("modules") == {name: pins[name] for name in stock.PINS[key]}
        and meta.get("loaded_version_verified") is False
    )


def assess(r):
    require(
        r.get("manifest") == stock.LEASE_SLOT_INVENTORY
        and r["profile"] == "M2C3+lease"
        and all(
            r[k] is False
            for k in (
                "hardware_clearance",
                "loaded_modules_verified",
                "router_history_verified",
                "link_ids_verified",
            )
        ),
        "invalid inventory scope",
    )
    require(
        not r["differences"]
        and "differences_after" not in r
        and not set(r["blockers"]).intersection(
            {"stock", "snapshot_changed", "application"}
        ),
        "unstable snapshot",
    )
    layer = r["application"]["base"]["system"]
    sources = match(layer, "app_utils", BRICKS_0131, "0.13.1")
    bridge = match(layer, "router_bridge", stock.PINS["router_bridge"], "0.5.0")
    groups = []
    for proc in r["application"]["cpu"]:
        by_mask = {}
        unknown = 0
        for t in proc["threads"]:
            label = ",".join(str(v) for v in t["cpus"])
            by_mask[label] = by_mask.get(label, 0) + t["count"]
            if t["name"] == "unknown":
                unknown += t["count"]
        groups.append({"entry": proc["entry"], "masks": by_mask, "unnamed": unknown})
    observed = r["router"]
    trace = observed["progress"]
    markers = trace.get("disk_strings", {})
    missing = [k for k in router.HISTORY_MARKERS if markers.get(k) is False]
    return {
        "inventory": {"regular": 104, "absent": 54},
        "app_subset": sources,
        "bridge_subset": bridge,
        "cpu": groups,
        "router": {
            "stage": trace.get("stage"),
            "package": trace.get("version"),
            "error": observed["result"].get("reason"),
            "missing_disk_markers": missing,
            "repeat_equal": "router_after" not in r,
            "same_executable": trace.get("running_file_matches"),
        },
        "loaded_version_verified": False,
        "history_verified": False,
        "hardware_clearance": False,
    }


def join(inventory, replay):
    data = assess(inventory)
    require(
        data["app_subset"] and replay.get("app_sources") == BRICKS_0131,
        "framework sources do not match",
    )
    require(replay.get("hardware_clearance") is False, "not an offline rehearsal")
    for key, fault in (
        ("stop", "stop brick"),
        ("voice", "close voice"),
        ("peripheral", "peripheral exception"),
        ("timeout", "brick timeout"),
    ):
        require(
            replay["cases"][key]["calls"] == [[fault, 120, False]], "false stop receipt"
        )
    for key, pages in (("normal", 117), ("loss", 120)):
        require(
            replay["cases"][key]["calls"] == [["", pages, True], ["startup", 0, False]],
            "positive control",
        )
    return data | {"offline_stop_faults_rejected": 4}


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("inventory", type=Path)
    p.add_argument("replay_log", type=Path)
    args = p.parse_args()
    log = args.replay_log.read_text()
    print(
        json.dumps(
            join(
                json.loads(args.inventory.read_text()),
                json.loads(log[log.index("{") :]),
            ),
            indent=2,
        )
    )
