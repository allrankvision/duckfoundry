"""Offline host opportunity bounds, never a delivery or motion guarantee."""

import json
import struct
from bisect import bisect_left

import m2_dispatch_bound as bound
from m2_historical_lineage import PINS, ROOT, checked, read_window, require

GAP = 14_000_000


def first_free(lo, hi, cost, pauses):
    """Inclusive start domain. A write ending at a GC start is excluded."""
    for begin, end in pauses:
        if lo > end:
            continue
        if lo + cost < begin:
            break
        lo = end + 1
    return lo if lo <= hi else None


class Timeline:
    def __init__(self, name):
        rows, tx, self.words = read_window(name)
        self.rx = {r[0]: r for r in rows}
        self.tx = {t[0]: t for t in tx}
        self.rows = rows
        self.stamps = [r[17] for r in rows]
        d = ROOT / ("m2-controller-202612" + name) / "probe01"
        info = json.loads(checked((d / "info.json").read_bytes(), PINS[name][0]))
        gc = checked((d / "tape2.bin").read_bytes(), info["sha256"][2])
        self.pauses = sorted((a, b) for _, a, b in struct.iter_unpack("<I2Q", gc))

    def latest(self, cmd):
        return self.rows[bisect_left(self.stamps, self.tx[cmd][5]) - 1][0]

    def window(self, source, cost, clearance, lo, hi, split=False):
        r = self.rx[source]
        n = self.rx[source + 1]
        require(r[7:9] == (225, 32767) and not r[15], "unhealthy")
        lo = max(lo, r[17] + clearance + 1)
        hi = min(
            hi,
            n[17] - (0 if split else cost) - 1,
            r[16] + bound.LIMIT * 1000 - 1 - cost,
        )
        return first_free(lo, hi, cost, self.pauses)

    def fixed(self, tick, cost, clearance):
        cmd = self.rx[tick - 1][3]
        a, b = self.tx[cmd], self.tx[cmd + 1]
        first, last = self.latest(cmd), self.latest(cmd + 1)
        room = b[5] - a[6] - 2 * GAP - cost
        for src in range(first + 1, last):
            if not first // 2 < src // 2 < last // 2:
                continue
            y = self.rx[tick]
            if bound.bounds(y[1], y[6], self.rx[src][1])[1] >= bound.LIMIT:
                continue
            start = self.window(src, cost, clearance, a[6] + GAP, b[5] - GAP - cost)
            if start is not None:
                require(start + cost < self.rx[tick - 1][16], "already missed")
                require(y[3] == cmd + 1 and src < tick - 1, "check next adoption")
                return {
                    "frame": src,
                    "advance_ns": b[5] - start,
                    "room_ns": room,
                    "latest_take": tick - 1,
                    "age_ceiling_us": bound.bounds(y[1], y[6], self.rx[src][1])[1],
                }
        return {"frame": None, "room_ns": room, "slot_gap": last // 2 - first // 2}

    def joint(self, cost, clearance, split=False):
        # Preserve both outer neighbors. Move two existing ordinary DISARM
        # calls within their original candidate frames, retain their durations.
        p, a, b, n = (self.tx[i] for i in range(11876, 11880))
        f, g = self.latest(a[0]), self.latest(b[0])
        require((f, g) == (24315, 24321), "different neighborhood")
        require(
            self.latest(p[0]) // 2 < f // 2 and self.latest(n[0]) // 2 > g // 2,
            "neighbor slot conflict",
        )
        ca, cb = a[6] - a[5], b[6] - b[5]
        a0 = self.window(f, ca, clearance, p[6] + GAP, a[5])
        if a0 is None:
            return None
        for src in range(f + 1, g):
            if not f // 2 < src // 2 < g // 2:
                continue
            y = self.rx[24323]
            if bound.bounds(y[1], y[6], self.rx[src][1])[1] >= bound.LIMIT:
                continue
            mid = self.window(
                src, cost, clearance, a0 + ca + GAP, n[5] - 2 * GAP - cost - cb, split
            )
            if mid is None:
                continue
            b0 = self.window(
                g, cb, clearance, max(b[5], mid + cost + GAP), n[5] - GAP - cb
            )
            if b0 is None:
                continue
            # Choose the latest first call compatible with this insertion.
            latest_a = min(a[5], mid - GAP - ca)
            require(
                self.window(f, ca, clearance, latest_a, latest_a) == latest_a,
                "first call collision",
            )
            require(
                latest_a + ca < self.rx[24320][16]
                and mid + cost < self.rx[24322][16]
                and b0 + cb < self.rx[24323][16],
                "causality",
            )
            return {
                "frame": src,
                "advance_a_ns": a[5] - latest_a,
                "delay_b_ns": b0 - b[5],
                "spare_ns": n[5] - b0 - cb - GAP,
            }
        return None


def ceiling(fits):
    """Largest whole ns under these fixed guards. Feasibility decreases with cost."""
    if not fits(0):
        return None
    lo, hi = 0, 100_000_000
    require(not fits(hi), "search domain")
    while hi - lo > 1:
        mid = (hi + lo) // 2
        if fits(mid):
            lo = mid
        else:
            hi = mid
    return lo


def run():
    data = {}
    for name in list(PINS)[:2]:
        ticks = bound.run(name)["residual"]
        timeline = Timeline(name)
        for clearance in (0, 500000, 2000000):
            caps = data.setdefault("ceilings_ns", {}).setdefault(str(clearance), {})
            for tick in ticks:
                caps[str(tick)] = ceiling(
                    lambda c, t=tick, tl=timeline, g=clearance: (
                        tl.fixed(t, c, g)["frame"] is not None
                    )
                )
            if 24323 in ticks:
                caps["split"] = ceiling(
                    lambda c, tl=timeline, g=clearance: tl.joint(c, g, True) is not None
                )
                caps["joint"] = ceiling(
                    lambda c, tl=timeline, g=clearance: tl.joint(c, g) is not None
                )
            for cost in (0, 1000000, 2000000, 4000000):
                key = f"{clearance}/{cost}"
                result = data.setdefault(key, {})
                for tick in ticks:
                    result[str(tick)] = timeline.fixed(tick, cost, clearance)
                if 24323 in ticks:
                    result["joint"] = timeline.joint(cost, clearance)
                    result["split"] = timeline.joint(cost, clearance, True)
    return data


if __name__ == "__main__":
    print(json.dumps(run()))
