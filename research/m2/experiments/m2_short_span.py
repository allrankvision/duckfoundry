"""Compare rt02 writes with pinned, non-simultaneous boot caches. Offline only."""

import hashlib
import json
from collections import Counter

import m2_short_settings as settings
import m2_short_write
import m2_tx_review as tx

MANIFEST = "fe28082da72dbb3f89d16043a785992806eaa6976f7d5c4b60713e51f5bb90da"


def captures():
    for batch in (
        "20261218-onsite",
        "20261218-link-charged",
        "20261219-p0-rt",
        "20261219-p0-rt02",
        "20261219-p0-watch",
    ):
        onsite = batch == "20261218-onsite"
        for group in ("diag01", "diag02", "yaw01", "yaw02") if onsite else ("probe01",):
            for label in (
                ("pre", "ready", "on_device", "post") if onsite else ("pre", "post")
            ):
                path = (
                    settings.RUNS
                    / ("m2-controller-" + batch)
                    / group
                    / (label + ".json")
                )
                yield (
                    str(path.relative_to(settings.RUNS)),
                    json.loads(path.read_bytes())["settings_capture"],
                )


def snapshot(capture):
    settings.check(
        capture["complete_transport"] is True
        and capture["boot_only"] is True
        and capture["simultaneous"] is False,
        "capture scope",
    )
    packets = list(map(bytes.fromhex, capture["packets"]))
    data = settings.decode(packets)
    # Keep duration, digest and every response. Exclude the per-query counter.
    key = hashlib.sha256(b"".join(p[8:] for p in packets)).hexdigest()
    return hashlib.sha256(b"".join(packets)).hexdigest(), key, data


def review():
    paths = []
    unique = {}
    for path, capture in captures():
        digest, key, data = snapshot(capture)
        paths.append([path, digest])
        unique[key] = data
    manifest = hashlib.sha256(
        json.dumps(paths, separators=(",", ":")).encode()
    ).hexdigest()
    settings.check(manifest == MANIFEST, "archive changed")
    counts = Counter()
    for cache in unique.values():
        for axis in cache["axes"]:
            counts[
                axis["mode33"], axis["protection28"], axis["goal44"], axis["speed46"]
            ] += 1
    return {
        "files": len(paths),
        "manifest": manifest,
        "distinct_payloads": len(unique),
        "mode_protection_current_speed_counts": [
            [*key, n] for key, n in sorted(counts.items())
        ],
        "durations_us": sorted(c["duration_us"] for c in unique.values()),
        "simultaneous": False,
        "hardware_clearance": False,
    }


def schedule(replay):
    """Sensitivity only. The archived controller reads before its output."""
    main = tx.checked(
        m2_short_write.SKETCH / "sketch.ino",
        "fd2d43fda3391bab7bea0c379ae63420e125814bdf8934d76ab8fc3877942cf5",
    )
    settings.check(
        "setTorqueEnable(false);" in main
        and "readAllState(); Serial1.flush();" in main
        and not any(
            call in main
            for call in (
                "syncWriteGoalsFromDesPos(",
                "sendMotorDesPos(",
                "measuredSeat.send(",
            )
        ),
        "rt02 control",
    )
    source = tx.checked(
        tx.EVENTS, "ac3831404884bd32aa589e9c189ab5ed58985dd0d8b2691903f675c59c2c55e6"
    )
    events = [
        event for line in source.splitlines() for event in json.loads(line)["events"]
    ]
    baseline = tx.budget(events, 0)
    windows = [limit - start for _, start, limit, _, _ in events]
    fixed = replay["read_request_bytes"] + replay["reply_bytes_modeled"]
    totals = {}
    full, short = replay["goal_bytes"]
    for size in (full, replay["four"]["bytes"], short):
        elapsed = (fixed + size) * 10
        margin = min(windows) - elapsed
        extras = (margin - 1, margin, 500, 1000)
        totals[str(size)] = {
            "wire_us": elapsed,
            "min_margin_us": margin,
            "late_by_extra_us": {
                str(extra): sum(elapsed + extra >= w for w in windows)
                for extra in extras
            },
        }
    settings.check(
        totals[str(full)]["min_margin_us"] == baseline["min_margin_us"], "baseline"
    )
    return {
        "events": len(events),
        "modeled": totals,
        "rt02_goal_saving_us": 0,
        "drive_verified": False,
    }


if __name__ == "__main__":
    replay = m2_short_write.run()
    print(
        json.dumps(
            {"cache": review(), "replay": replay, "schedule": schedule(replay)},
            indent=2,
        )
    )
