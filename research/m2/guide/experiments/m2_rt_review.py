"""Cross-check the M2Q1 DISARM-only bench. Read local evidence, never grant authority.

Keep M2L1 control ticks inclusive, M2D1 sends half-open and the independent
host source slots fixed (3000..182999). Do not subtract clocks on different CPUs.
"""

import argparse
import json
from collections import Counter
from itertools import pairwise
from pathlib import Path

from m2_probe_report import CHANNELS, DROP_REASONS
from m2_shadow_review import require, unpack
from m2_shadow_review import review as review_shadow

FIRST, STOP = 1500, 91500
MAGIC = 0x4D325131


def decode_rt(w, c, drops, *, profile="rt01"):
    require(profile in ("rt01", "rt02"), "unknown bench profile")

    def attempts(channel):
        return 4 if channel == 0 or (profile == "rt02" and channel in (2, 6)) else 3

    require(
        type(w) is list
        and len(w) == 142
        and all(type(n) is int and 0 <= n < 2**32 for n in w)
        and w[0] == MAGIC
        and drops is not None,
        "unverified M2Q1 or M2D1",
    )
    lo, hi = c["first_seq"], c["last_seq"]
    require(
        lo == 3000
        and hi > lo
        and w[1] == w[2] + w[3]
        and w[2] == c["packets"]
        and not w[7],
        "callback/adoption mismatch",
    )
    if w[3]:
        require(lo <= w[4] <= hi and 2 <= w[6] <= 1 + w[3], "invalid first overwrite")
    else:
        require(not any(w[4:7]), "orphan overwrite")
    require(
        w[12] == c["notify_drops"] == drops["primary"] + drops["other"],
        "different final rejection counts",
    )
    rows = {}
    for i, name in enumerate(CHANNELS):
        start = 13 + 5 * i
        planned, ok, retries, capacity, recovered = w[start : start + 5]
        lost = planned - ok
        initial = recovered + lost
        limit = attempts(i) - 1
        require(
            0 <= recovered <= ok <= planned <= hi - lo
            and lost == sum(drops["failures"].get(name, {}).values())
            and capacity <= initial
            and recovered <= retries <= limit * (capacity if i else initial),
            "impossible send row: " + name,
        )
        rows[name] = {
            "planned": planned,
            "accepted": ok,
            "extra_attempts": retries,
            "first_failed": initial,
            "first_capacity": capacity,
            "recovered": recovered,
            "rejected": lost,
        }
    require(w[11] == rows["state"]["first_failed"], "different primary failure counts")

    def events(offset, cap, total, primary):
        out = []
        for i in range(cap):
            k = offset + 4 * i
            seq, tag, room, size = w[k : k + 4]
            if i >= total:
                require(not (seq or tag or room or size), "orphan event")
                continue
            ch, n, first, last = ((tag >> b) & 255 for b in (0, 8, 16, 24))
            require(
                lo <= seq < hi
                and (not out or seq >= out[-1]["seq"])
                and ch < len(CHANNELS)
                and 1 <= n <= attempts(ch)
                and 0 < first < len(DROP_REASONS)
                and last < len(DROP_REASONS)
                and ((ch == 0) if primary else (last > 0))
                and (first == last if n == 1 else (first == 3 if ch else first <= 3))
                and size >> 16 <= w[10],
                "invalid send event",
            )
            before, after, length = room & 65535, room >> 16, size & 65535
            require(
                (first != 3 or before < length)
                and (last != 3 or after < length)
                and (last or after >= length > 0),
                "capacity inconsistent with packet",
            )
            out.append(
                {
                    "seq": seq,
                    "channel": CHANNELS[ch],
                    "tries": n,
                    "first": DROP_REASONS[first],
                    "last": DROP_REASONS[last] if last else "accepted",
                    "first_room": before,
                    "last_room": after,
                    "bytes": length,
                    "cost_us": size >> 16,
                }
            )
        return out

    first = events(78, 12, w[11], True)
    final = events(126, 4, w[12], False)
    if final:
        f = final[0]
        require(
            drops["first"]
            == {"seq": f["seq"], "channel": f["channel"], "reason": f["last"]},
            "different first rejection",
        )
    require(len({e["seq"] for e in first}) == len(first), "repeated primary event")
    for (ch, reason), count in Counter(
        (e["channel"], e["last"]) for e in final
    ).items():
        require(
            count <= drops["failures"].get(ch, {}).get(reason, 0),
            "rejection detail mismatch",
        )
    if w[11] <= 12:
        require(
            sum(e["last"] == "accepted" for e in first) == rows["state"]["recovered"]
            and sum(e["first"] == "capacity" for e in first)
            == rows["state"]["first_capacity"]
            and sum(e["tries"] - 1 for e in first) == rows["state"]["extra_attempts"],
            "incomplete retry ledger",
        )
    return {
        "callbacks": w[1],
        "adopted": w[2],
        "overwritten": w[3],
        "first_overwrite": {"tick": w[4], "command": w[5], "batch": w[6]}
        if w[3]
        else None,
        "max_payload": w[8] & 65535,
        "send_window": w[8] >> 16,
        "geometry_changes": w[9],
        "max_notify_us": w[10],
        "channels": rows,
        "primary_events": first,
        "final_events": final,
        "primary_unlogged": max(0, w[11] - 12),
        "final_unlogged": max(0, w[12] - 4),
    }


def clock_slots(timing, tx, first=FIRST, stop=STOP):
    rows = [x for x in tx if first <= x.source // 2 < stop]
    slots = [x.source // 2 for x in rows]
    require(
        rows
        and all(x.mode == 0 for x in rows)
        and all(b > a for a, b in pairwise(slots)),
        "duplicate, nonidle or reversed pulse",
    )
    inner = sum(b - a - 1 for a, b in pairwise(slots))
    edge = slots[0] - first + stop - 1 - slots[-1]
    require(
        (timing["first"], timing["last"], timing["skipped"], timing["sends"])
        == (slots[0], slots[-1], inner, len(slots))
        and inner + edge + len(slots) == stop - first,
        "source slots disagree with independent timing",
    )
    gaps = [b.begin - a.begin for a, b in pairwise(rows)]
    return {
        "expected": stop - first,
        "pulses": len(slots),
        "missing": inner + edge,
        "edge_missing": edge,
        "missing_ranges": [
            [a + 1, b - 1] for a, b in pairwise([first - 1, *slots, stop]) if b - a > 1
        ],
        "tx_min_ns": min(gaps, default=None),
        "tx_below_14ms": sum(dt < 14_000_000 for dt in gaps),
        "tx_max_ns": max(gaps, default=None),
    }


def check_periodic(rows):
    """Bounds independent of phase. The report calendar advances on primary success.

    Survey, origin and settings have additional eligibility checks, so a missing
    attempt on them cannot be inferred from the calendar alone.
    """
    accepted = rows["state"]["accepted"]
    missing = {}
    for name, period in (
        ("pair", 100),
        ("raw", 20),
        ("diagnostics", 10),
        ("voltage", 100),
        ("boot_pd", 100),
    ):
        low = accepted // period
        high = (accepted + period - 1) // period
        n = rows[name]["planned"]
        if not low <= n <= high:
            missing[name] = {"expected": [low, high], "attempted": n}
    return missing


def verify_late_samples(t):
    """Validate per-step evidence. These rows use the feedback at loop end."""
    late = t["late_starts"]
    require(
        isinstance(late, list)
        and len(late) <= 128
        and type(t["late_total"]) is int
        and t["late_total"] >= 0,
        "invalid step detail",
    )
    seen = 0
    for row in late:
        require(
            type(row) is list
            and len(row) == 7
            and all(type(v) is int for v in row[:6]),
            "invalid step row",
        )
        seq, n, delay, wall, cpu, warm, compute = row
        require(
            3000 <= seq < 183000
            and n >= 1
            and min(wall, cpu, warm) >= 0
            and (compute is None or (type(compute) is int and compute >= 0))
            and n * 20000000 - 2 <= wall + delay <= (n + 1) * 20000000 + 2,
            "loop clock mismatch",
        )
        seen += n
    require(
        seen == t["late_total"] or (len(late) == 128 and seen < t["late_total"]),
        "inconsistent missed step count",
    )
    require(
        type(t["boot_collect"]) is list
        and len(t["boot_collect"]) == 3
        and t["boot_collect"][1] > 0,
        "missing boot sample",
    )


def review(folder):
    result = review_shadow(folder)
    c = result["probe"]["counters"]
    clock = json.loads((folder / "clock.json").read_bytes())
    t = clock["timing"]
    profile = t.get("profile", "rt01")
    rt = decode_rt(clock["words"], c, result["drops"], profile=profile)
    rt["profile"] = profile
    rx, tx, _ = unpack(folder)
    slots = clock_slots(t, tx)
    blocked = set(result["blockers"])
    rt["periodic_mismatch"] = check_periodic(rt["channels"])
    if rt["periodic_mismatch"]:
        blocked.add("auxiliary_schedule_mismatch")
    if t["error"] or not 0 <= t["obsolete"] <= t["steps"] or not t["steps"]:
        blocked.add("shadow_or_clock_error")
    if (
        t["shortest_gap"] is None
        or t["shortest_gap"] < 14_000_000
        or t["max_age"] >= 75_000_000
    ):
        blocked.add("clock_timing")
    if slots["tx_below_14ms"]:
        blocked.add("tx_short_spacing")
    if profile == "rt02":
        verify_late_samples(t)
    if slots["missing"]:
        blocked.add("idle_clock_missed_slots")
    if rt["overwritten"]:
        blocked.add("pending_overwrite")
    if not rt["max_payload"] or not rt["send_window"] or rt["geometry_changes"]:
        blocked.add("unknown_or_changed_geometry")
    if rt["channels"]["state"]["planned"] != c["last_seq"] - c["first_seq"]:
        blocked.add("unaccounted_primary_schedule")
    missing = {
        k
        for a, b in result["timing"]["holes"]
        for k in range(a, min(b + 1, c["last_seq"]))
    }
    rejected = {
        e["seq"]
        for e in rt["primary_events"] + rt["final_events"]
        if e["channel"] == "state" and e["last"] != "accepted"
    }
    if missing != rejected or len(rejected) != rt["channels"]["state"]["rejected"]:
        blocked.add("unpaired_state_loss")
    active = [a for a in rx if c["first_seq"] <= a.seq <= c["last_seq"]]
    new = [r for r in active if r.age == 0]
    if not result["timing"]["missing"] and len(new) != c["packets"]:
        blocked.add("echo_count_mismatch")
    # Both probes include the first adoption. An overwrite at that boundary may
    # involve a command before the first observable order check.
    if rt["overwritten"] < c["sequence_errors"]:
        blocked.add("unexplained_order_error")
    rt.update(
        clock=t,
        slots=slots,
        visible_adoptions=len(new),
        paired_state_losses=sorted(missing & rejected),
        inference_missed=result["timing"]["missed"],
        old_source_margin_us=75000 - c["max_source_us"],
    )
    result.update(rt=rt, blockers=sorted(blocked), hardware_clearance=False)
    return result


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("folder", type=Path)
    result = review(ap.parse_args().folder)
    print(json.dumps(result, indent=2, allow_nan=False))
    raise SystemExit(int(bool(result["blockers"])))
