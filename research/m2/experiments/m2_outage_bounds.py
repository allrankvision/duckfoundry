"""Conditional bounds for archived stock firmware. No device interaction."""
import hashlib
import json
import struct
from pathlib import Path

RUNS = Path(__file__).resolve().parents[1] / "runs"
CACHE = RUNS / "m2-luwu-inventory-20261221"
BASE = RUNS / "m2-goal-p0return-20261220/stock"
MOD = 2**32
TICK = 10000


def require(ok):
    if not ok:
        raise ValueError("inconsistent archive or unsupported counter wrap")


def bounds(first, reports, pairs):
    """Assume one epoch, 1-based windows, first issue incomplete, clean => complete."""
    require(0 < first <= reports[0][0] <= pairs[0][0])
    end, complete, incomplete = pairs[-1]
    require(end < MOD and complete >= first - 1 and incomplete > 0)
    previous = (first, first - 1, 1)
    for seq, good, bad in pairs:
        require(good + bad == seq and all(x >= y for x, y in zip((seq, good, bad), previous)))
        previous = seq, good, bad
    post = complete - (first - 1)
    longest = (incomplete + post) // (post + 1)
    latest = end
    prev_seq, prev_issues = first, 1
    for seq, issues in reports:
        require(0 <= issues - prev_issues <= seq - prev_seq and seq <= end)
        require(seq - issues <= complete)
        if seq - issues == complete:
            latest = min(latest, seq)
        prev_seq, prev_issues = seq, issues
    return dict(first=first, complete_after_first=post,
                incomplete_including_first=incomplete,
                longest_incomplete_at_least=max(longest, end - latest),
                last_complete_at_most=latest, known_suffix=end - latest,
                pair_delta=pairs[-1][0] - pairs[0][0])


def imu_errors(attempts, errors):
    # S successful initializations. Each but the last needs at least 3
    # failed reads (or 10 zero frames) before another init can occur.
    max_success = min(attempts, (errors - attempts + 3) // 2)
    require(1 <= max_success <= attempts < MOD and 0 <= errors < MOD)
    return dict(success_at_most=max_success, failed_init_at_least=attempts - max_success,
                read_errors_at_most=errors - attempts + max_success)


def offsets(anchor, seq, stamp):
    """Two nearest lifts around target. Neither lift is identified."""
    frame, sample = anchor
    require(0 < frame <= seq < MOD and 0 <= stamp < MOD and 0 <= sample < MOD)
    expected = sample + (seq - frame) * TICK
    turns = (expected - stamp) // MOD
    return {k: stamp + k * MOD - expected for k in (turns, turns + 1)}


def checked(path, pin):
    data = path.read_bytes()
    require(hashlib.sha256(data).hexdigest() == pin)
    return data


def review():
    pins = {Path(path).name: digest for digest, path in (
        line.split() for line in (CACHE / "hashes.txt").read_text().splitlines()
    )}

    def raw(name):
        return json.loads(checked(CACHE / "cache" / name, pins[name]))["raw"]

    files = json.loads(checked(BASE / "binding.json",
        "22afb65f30b7e2a4e32ce482a871958f87f33c0d3effd0b41ed1524bef6b0982"))["files"]
    for name in ("sketch.ino", "scs_bus.h", "protocol.h"):
        rel = "sketch/" + name
        checked(RUNS / "m2-controller-20261218-link-charged/base" / rel, files[rel])
    health = json.loads(checked(CACHE / "health.json", pins["health.json"]))
    require(health["raw_mask"] == 0 and health["imu_ok"] is False)
    origin = raw("origin.json")
    reports = []
    for slot, key in enumerate(("first_anomaly", "first_full_bit1", "first_nonfull_bit1"), 1):
        blob = bytes.fromhex(origin[key])
        require(len(blob) == 152 and blob[:4] == b"DQO2" and blob[4] == slot)
        seq, window, issues = struct.unpack_from("<3I", blob, 8)
        if slot == 1:
            first = window
            require(first and not any(blob[28:]))
        reports.append((seq, issues))
    pairs = [struct.unpack_from("<3I", bytes.fromhex(raw(name)["packet"]))
             for name in ("pair1.json", "pair2.json")]
    a, b = (raw(name) for name in ("a.json", "b.json"))
    ra, rb = a["mcu_runtime"], b["mcu_runtime"]
    require(ra["imu_us"] == rb["imu_us"] == a["bench_imu_us"] == b["bench_imu_us"])
    require(ra["imu_seq"] == rb["imu_seq"] > 0 and not a["mcu_overruns"] and not b["mcu_overruns"])
    require(ra["bridge_ready_us"] == rb["bridge_ready_us"])
    trace = checked(BASE / "baseline/windows.jsonl",
        "a053a19353a7baaf8054afb8b4fe15583515e37bc92adf875d605ee360eb0614")
    anchors = {}
    for line in trace.splitlines():
        batch = json.loads(line)
        require(batch["raw"]["mcu_overruns"] == 0 and
                batch["raw"]["mcu_runtime"]["bridge_ready_us"] == rb["bridge_ready_us"])
        for r in batch["setup"]["events"]:
            if r["kind"] == "feedback":
                require(anchors.setdefault(r["seq"], r["sample_us"]) == r["sample_us"])
    target = [sample + (first - frame) * TICK for frame, sample in anchors.items()]
    return dict(hardware_clearance=False, health_seq=health["mcu_seq"],
                reports=reports, pairs=pairs, survey=bounds(first, reports, pairs),
                imu_b=imu_errors(rb["imu_init_attempts"], rb["imu_errors"]),
                imu_stamp=rb["imu_us"], anchor_count=len(anchors),
                first_nominal_us=[min(target), max(target)],
                nearest_imu_offsets_us=offsets(min(anchors.items()), first, rb["imu_us"]))


if __name__ == "__main__":
    print(json.dumps(review(), indent=2))
