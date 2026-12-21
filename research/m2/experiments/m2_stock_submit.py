"""Offline review of the 17 Dec shadow ring. Never requests a live trace."""

import argparse
import hashlib
import json
from pathlib import Path

if __package__:
    from .m2_stock_slot import PINS, _intervals
    from .m2_stock_window import LIMIT_US, MOD, require, word
else:
    from m2_stock_slot import PINS, _intervals
    from m2_stock_window import LIMIT_US, MOD, require, word

TRACE = "6bd6c6f23bf6aa7dec3b08d0b3f50ee2f6c5f6a10a4489f6813e7ad354054d71"
HOST = "efbf165aadc5807db907b2a25d521d8e5d0b17f3ab8cb9b0d6ac7010c6ae9bd2"


def compare(pair, a, b, percent):
    """Host us per MCU us within 1 +/- percent/100. Allow 2 us per host stamp."""
    require(0 <= percent <= 10, "clock assumption")
    lo, hi = pair["slot_write_gap_us"]
    gap = [max(0, b[0] - a[1] - 4000) // 1000, (b[1] - a[0] + 4999) // 1000]
    change = [
        lo * (100 - percent) // 100 - gap[1],
        (hi * (100 + percent) + 99) // 100 - gap[0],
    ]
    return {**pair, "notify_gap_us": gap, "notify_to_slot_change_us": change}


def review(data, percent):
    require(data["schema"] == 1 and data["session"], "session")
    rows = []
    calls = {}
    tick = inf = source = None
    last = reverse = 0
    events = data["events"]
    epoch = events[0]["epoch"] if "epoch" in events[0] else events[1]["epoch"]
    last_cmd = last_cycle = None
    for i, e in enumerate(events):
        kind, n = e["kind"], e["ns"]
        require(type(n) is int and n > 0, "timestamp")
        # inference is timed before acquiring the lock to append it.
        if kind == "inference":
            require(
                inf is None
                and (
                    i == 0 or (tick and tick["cycle"] == e["cycle"] and tick["ns"] <= n)
                ),
                "inference",
            )
            reverse += n < last
            inf = e
            continue
        require(e["epoch"] == epoch and n >= last, "locked order")
        last = n
        if kind == "feedback":
            require(
                e["enabled"] is False
                and e["mask"] == 32767
                and e["imu_ok"] is True
                and e["watchdog"] is False
                and e["servo_errors"] == [0] * 15
                and all(
                    word(e[k]) for k in ("seq", "command_seq", "sample_us", "imu_us")
                )
                and (e["sample_us"] - e["imu_us"]) % MOD < LIMIT_US,
                "feedback",
            )
            if rows:
                prev = rows[-1]
                require(
                    (e["seq"] - prev["seq"]) % MOD == 1
                    and 0 < (e["sample_us"] - prev["sample_us"]) % MOD < LIMIT_US
                    and (e["imu_us"] - prev["imu_us"]) % MOD < MOD // 2
                    and e["command_seq"] - prev["command_seq"] in (0, 1),
                    "discontinuity",
                )
            require(last_cmd is None or e["command_seq"] <= last_cmd, "premature echo")
            rows.append(e)
        elif kind == "tick":
            require(tick is None and inf is None and e["mode"] == "shadow", "tick")
            tick = e
            source = rows[-1] if rows else None
        else:
            require(
                kind == "submit"
                and e["command_mode"] == 0
                and inf
                and inf["cycle"] == e["cycle"]
                and inf["source_seq"] == e["source_seq"]
                and inf["ns"] <= n,
                "submit",
            )
            cmd = e["command_seq"]
            require(
                word(cmd)
                and (
                    last_cmd is None
                    or (cmd == last_cmd + 1 and e["cycle"] == last_cycle + 1)
                ),
                "command gap",
            )
            if source:
                require(source["seq"] == e["source_seq"], "wrong source")
                # Feedback cannot be appended while notify holds the lock.
                calls[cmd] = (max(inf["ns"], rows[-1]["ns"]), n)
            last_cmd, last_cycle = cmd, e["cycle"]
            tick = inf = source = None
    require(
        rows and tick is None and inf is None and last_cycle == data["cycle"],
        "truncated cycle",
    )
    pairs = [
        compare(p, calls[a], calls[b], percent)
        for p in _intervals(rows)
        for a, b in [p["commands"]]
        if a in calls and b in calls
    ]
    require(pairs, "no linked pairs")
    return {
        "hardware_clearance": False,
        "rate_percent": percent,
        "frames": len(rows),
        "bounded_calls": len(calls),
        "unseen_tail": last_cmd - rows[-1]["command_seq"],
        "reordered_inference": reverse,
        "pairs": len(pairs),
        "widest_gap": max(pairs, key=lambda x: x["notify_gap_us"][1]),
        "possible_75ms": sum(p["notify_gap_us"][1] >= LIMIT_US for p in pairs),
        "increased": sum(p["notify_to_slot_change_us"][0] > 0 for p in pairs),
        "largest_lower_bound": max(
            pairs, key=lambda x: x["notify_to_slot_change_us"][0]
        ),
    }


def archive(root):
    raw = (root / "baseline/trace.json").read_bytes()
    pins = json.loads((root / "host/transaction.json").read_bytes())["before"]
    require(
        hashlib.sha256(raw).hexdigest() == TRACE
        and hashlib.sha256((root / "host/controller.py").read_bytes()).hexdigest()
        == pins["python/controller.py"]
        == HOST
        and all(pins[k] == PINS[k] for k in ("sketch/sketch.ino", "python/wire.py")),
        "archive identity",
    )
    data = json.loads(raw)
    for name in ("before", "end"):
        t = json.loads((root / f"baseline/{name}.json").read_bytes())
        t = t.get("end", t)
        require(
            t["setup"]["session"] == data["session"]
            and t["raw"]["mcu_runtime"]["servo_writes"] == 0,
            "baseline",
        )
    return [review(data, p) for p in (1, 10)]


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    print(json.dumps(archive(parser.parse_args().root), indent=2))
