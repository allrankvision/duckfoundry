"""Offline M1.5 ingestion. All sources must be from one explicitly inventoried robot."""

import argparse
import gzip
import hashlib
import json
import math
from collections import Counter
from pathlib import Path

from m2_alarm_history import analyze
from m2_boot_survey import IDS, decode

ROOT = Path(__file__).resolve().parents[1]
SCHEMA = "duckfoundry.health/v1"
FIELDS = (
    "epoch",
    "ns",
    "seq",
    "sample_us",
    "enabled",
    "mask",
    "angles",
    "targets",
    "servo_errors",
    "imu_ok",
    "posture_status",
    "watchdog",
)


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def serialize(value):
    return json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(",", ":"))


def normalize(row):
    r = {k: row.get(k) for k in FIELDS}
    if (
        not all(
            type(r[k]) is int and r[k] >= 0
            for k in ("ns", "epoch", "seq", "sample_us", "mask")
        )
        or r["mask"] > 32767
        or max(r["seq"], r["sample_us"]) >= 2**32
        or type(r["enabled"]) is not bool
    ):
        raise ValueError("Invalid frame identity, state or mask")
    for key in ("angles", "targets"):
        if len(r[key]) != 15 or any(
            type(x) not in (float, int) or not math.isfinite(x) for x in r[key]
        ):
            raise ValueError("Invalid angles")
    codes = r["servo_errors"]
    if codes is not None and (
        len(codes) != 15 or any(type(c) is not int or not 0 <= c <= 255 for c in codes)
    ):
        raise ValueError("Invalid alarm vector")
    return r


def read_sources(folder, paths, survey_files=()):
    seen = {}
    sources, groups = [], {}
    for name in paths:
        raw = (folder / name).read_bytes()
        if name.endswith(".jsonl"):
            rows = [json.loads(line) for line in raw.splitlines()]
        else:
            doc = json.loads(raw)
            if isinstance(doc, dict) and doc.get("motor_ids") != list(IDS):
                raise ValueError("Motor order mismatch")
            rows = doc if isinstance(doc, list) else doc["events"]
        new = []
        count = 0
        for row in rows:
            if row.get("kind") != "feedback":
                continue
            count += 1
            r = normalize(row)
            key = tuple(r[k] for k in ("ns", "epoch", "seq", "sample_us"))
            if key in seen:
                if r != seen[key]:
                    raise ValueError("Conflicting duplicate feedback")
                continue
            seen[key] = r
            new.append(r)
        if not count:
            raise ValueError("No feedback in " + name)
        source = digest(raw)
        group = "idle-survey16" if name in survey_files else source
        sources.append(
            {
                "file": name,
                "sha256": source,
                "frames": count,
                "added": len(new),
                "group": group,
            }
        )
        if new:
            groups.setdefault(group, []).extend(new)
    return sources, groups


def interval(a, b):
    if not a or a["epoch"] != b["epoch"] or (b["seq"] - a["seq"]) % 2**32 != 1:
        return None
    us = (b["sample_us"] - a["sample_us"]) % 2**32
    return us if 0 < us < 75000 else None


def p95(values):
    return (
        round(sorted(values)[math.ceil(0.95 * len(values)) - 1], 4) if values else None
    )


def alarm_context(rows, index, motor_index):
    """Evidence only. The next feedback can be delayed across the release edge."""
    curr = rows[index]
    bit = 1 << motor_index
    window = [curr]
    for j in range(index - 1, max(-1, index - 51), -1):
        prev = rows[j]
        if (
            not interval(prev, rows[j + 1])
            or not prev["mask"] & bit
            or prev["enabled"] != curr["enabled"]
        ):
            break
        window.append(prev)
    out = {
        "window_frames": len(window),
        "window_us": (curr["sample_us"] - window[-1]["sample_us"]) % 2**32,
        "positions": len({x["angles"][motor_index] for x in window}),
        "targets": len({x["targets"][motor_index] for x in window}),
        "tracking_deg": round(
            curr["angles"][motor_index] - curr["targets"][motor_index], 4
        ),
        "next_code": None,
        "next_off_ms": None,
        "host_gap_ms": None,
    }
    if index + 1 < len(rows):
        after = rows[index + 1]
        delta = (after["sample_us"] - curr["sample_us"]) % 2**32
        if (
            curr["epoch"] == after["epoch"]
            and (after["seq"] - curr["seq"]) % 2**32 == 1
            and 0 < delta < 2**31
        ):
            if after["mask"] & bit and after["servo_errors"] is not None:
                out["next_code"] = after["servo_errors"][motor_index]
            if curr["enabled"] and not after["enabled"]:
                out["next_off_ms"] = delta / 1000
            out["host_gap_ms"] = round((after["ns"] - curr["ns"]) / 1e6, 3)
    return out


def aggregate(groups):
    stats = [Counter() for _ in IDS]
    errors = [[] for _ in IDS]
    events, runs = [], []
    for source, frames in groups.items():
        prev = None
        counts = Counter()
        tracking = [[] for _ in IDS]
        for frame_index, r in enumerate(frames):
            gap = interval(prev, r)
            if prev and not gap:
                counts["breaks"] += 1
            if gap and prev["enabled"] == r["enabled"]:
                counts["powered_us" if r["enabled"] else "idle_us"] += gap
                if r["ns"] - prev["ns"] >= 75_000_000:
                    counts["host_late"] += 1
            codes = r["servo_errors"]
            counts["missing_codes"] += codes is None
            counts["bad_mask"] += r["mask"] != 32767
            counts["imu_unverified"] += r["imu_ok"] is not True
            for i, motor in enumerate(IDS):
                bit = 1 << i
                s = stats[i]
                if not r["mask"] & bit:
                    s["offline_frames"] += 1
                    continue
                linked = bool(gap and prev["mask"] & bit)
                active = linked and prev["enabled"] and r["enabled"]
                old = prev["servo_errors"] if linked else None
                if active:
                    s["powered_us"] += gap
                    if codes is not None and old is not None:
                        s["coded_us"] += gap
                if r["enabled"]:
                    err = abs(r["angles"][i] - r["targets"][i])
                    errors[i].append(err)
                    tracking[i].append(err)
                if codes is None:
                    continue
                code = codes[i]
                if code:
                    s["alarm_frames"] += 1
                    new = code if old is None else code & ~old[i]
                    if new:
                        if new & 2 and active and old is not None:
                            s["powered_bit1"] += 1
                        events.append(
                            {
                                "source": source,
                                "seq": r["seq"],
                                "motor": motor,
                                "code": code,
                                "new_bits": new if old is not None else None,
                                "powered": r["enabled"],
                                "evidence": "observed",
                                "root_cause": None,
                                "context": alarm_context(frames, frame_index, i),
                            }
                        )
            prev = r
        runs.append(
            dict(
                source=source,
                frames=len(frames),
                **counts,
                tracking_p95_deg=[p95(x) for x in tracking],
            )
        )
    return stats, errors, events, runs


def build(folder, manifest, output):
    cfg = json.loads(manifest.read_text())
    if cfg["motor_ids"] != list(IDS) or not cfg["device"] or not cfg["sources"]:
        raise ValueError("Expected single device and explicit motor mapping")
    sources, groups = read_sources(folder, cfg["sources"], cfg["survey_files"])
    if "idle-survey16" in groups:
        groups["idle-survey16"].sort(key=lambda r: r["ns"])
        if any(r["enabled"] for r in groups["idle-survey16"]):
            raise ValueError("Unexpected powered survey")
    stats, errors, events, runs = aggregate(groups)
    fixtures = ROOT / "experiments/fixtures" / cfg["fixtures"]
    history = analyze((fixtures / "events.jsonl").read_bytes())
    inventory = json.loads((fixtures / "boot.json").read_text())
    if inventory.get("boot_only") is not True:
        raise ValueError("Boot provenance missing")
    boot = decode(bytes.fromhex(inventory["packet"]))
    paired = json.loads((fixtures / "paired15.json").read_text())
    snap = paired["snapshot"]
    index = IDS.index(paired["motor"])
    matched = [
        e
        for e in events
        if e["source"] == cfg["paired_trace_sha256"]
        and (e["seq"], e["motor"], e["code"])
        == (snap["last"], paired["motor"], snap["header"][index])
    ]
    if (
        len(matched) != 1
        or snap["alarm_mask"] != 1 << index
        or snap["status"][index] != 2
        or snap["header"][index] != 2
    ):
        raise ValueError("Paired evidence does not match archived trace")
    if (
        snap["incomplete"]
        or snap["mismatch"]
        or snap["alarms"] != 1
        or snap["last"] > snap["seq"]
    ):
        raise ValueError("Incomplete or ambiguous paired evidence")
    matched[0].update(
        evidence="paired",
        status=2,
        voltage_v=snap["alarm_voltage"][index] / 10,
        temp_c=snap["alarm_temp"][index],
    )
    # Event-only history can overlap traces. Report candidate matches separately.
    for e in events:
        e["history_match"] = any(
            (t["seq"], t["motor"], t["enabled"], t["code"])
            == (e["seq"], e["motor"], e["powered"], e["code"])
            for t in history["transitions"]
        )
    devices = []
    for i, m in enumerate(IDS):
        s = stats[i]
        hist = history["bit1"]["by_id"].get(str(m), 0)
        suspect = bool(
            hist or s["alarm_frames"] or boot[m]["status"] or s["offline_frames"]
        )
        devices.append(
            {
                "id": m,
                "state": "SUSPECT" if suspect else "UNKNOWN",
                "boot": boot[m],
                "historical_bit1": hist,
                "alarm_frames": s["alarm_frames"],
                "offline_frames": s["offline_frames"],
                "powered_s": s["powered_us"] / 1e6,
                "coded_s": s["coded_us"] / 1e6,
                "powered_bit1": s["powered_bit1"],
                "observed_bit1_per_hour": s["powered_bit1"] * 3.6e9 / s["coded_us"]
                if s["coded_us"]
                else None,
                "tracking_p95_deg": p95(errors[i]),
            }
        )
    reference = next(x for x in runs if x["source"] == cfg["reference_sha256"])
    if (
        any(x["source"] == reference["source"] for x in events)
        or reference["missing_codes"]
        or reference.get("breaks")
        or reference["bad_mask"]
        or not reference.get("powered_us")
    ):
        raise ValueError("Invalid reference trial")
    blockers = []
    if any(d["state"] == "SUSPECT" for d in devices):
        blockers.append("unresolved_servo_alarm")
    if cfg["fall_review"]["state"] != "closed":
        blockers.append("post_fall_review_pending")
    if any(d["state"] == "UNKNOWN" for d in devices):
        blockers.append("unverified_motors")
    report = {
        "schema": SCHEMA,
        "device": cfg["device"],
        "motor_ids": IDS,
        "motors": devices,
        "history": history["bit1"],
        "history_sha256": history["sha256"],
        "events": events,
        "runs": runs,
        "sources": sources,
        "reference": reference["source"],
        "coverage": "archived_only",
        "blockers": blockers,
        "stand_allowed": False,
    }
    output.mkdir(parents=True, exist_ok=True)
    with gzip.open(output / "telemetry.jsonl.gz", "wt", encoding="utf8") as stream:
        for source, rows in groups.items():
            for r in rows:
                stream.write(serialize(dict(source=source, **r)) + "\n")
    (output / "health.json").write_text(serialize(report) + "\n")
    from hardware_panel import render

    (output / "index.html").write_text(render(report))
    return report


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument(
        "--inventory", type=Path, default=ROOT / "datasets/hardware/duck-01.json"
    )
    cli.add_argument("--output", type=Path, default=ROOT / "runs/hardware/duck-01")
    args = cli.parse_args()
    if not args.inventory.is_file():
        cli.error(
            "Local inventory required. For the published summary use hardware_panel.py instead."
        )
    report = build(ROOT / "runs", args.inventory, args.output)
    print(len(report["runs"]), len(report["events"]), report["motors"][9])
