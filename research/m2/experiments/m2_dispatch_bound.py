"""Frozen timing sensitivity for historical unloaded DISARM only.

The last locked RX stamp is a candidate for an independently generated
unloaded heartbeat. It cannot refresh an existing action or guarantee a
valid schedule. Do not infer exact selection time from the lock stamp.
"""

import json
from bisect import bisect_left
from itertools import pairwise

from m2_historical_lineage import PINS, analyze, read_window, require

LIMIT = 75000


def bounds(sample, work, source):
    # MCU start <= sample <= probe check <= start + work.
    low = (sample - source) % 2**32
    require(low < 2**31 and 0 < work < LIMIT, "bad time order")
    return low, low + work


def run(name):
    rx, tx, w = read_window(name)
    report = analyze(rx, tx, w)
    rx_by_seq = {r[0]: r for r in rx}
    tx_by_seq = {t[0]: t for t in tx}
    stamps = [r[17] for r in rx]

    def candidate(cmd):
        t = tx_by_seq[cmd]
        idx = bisect_left(stamps, t[5]) - 1
        require(
            0 <= idx < len(stamps) - 1 and stamps[idx + 1] != t[5],
            "ambiguous lock order",
        )
        r = rx[idx]
        require(
            r[0] >= t[1]
            and r[7:9] == (225, 32767)
            and not r[15]
            and 0 <= t[5] - r[16] < LIMIT * 1000,
            "no eligible shadow feedback",
        )
        return r

    old_ids = {x["tick"] for x in report["expired"]}
    uncertain = []
    residual = []
    details = []
    repeated = []
    changed = 0
    active = [r for r in rx if w[5] - 1 <= r[0] <= w[6]]
    prev = None
    for x, y in pairwise(active):
        if y[3] != x[3]:
            new = candidate(y[3])
            require(new[0] < y[0], "future source")
            if prev is not None and new[0] <= prev:
                repeated.append(y[3])
            prev = new[0]
            changed += int(new[0] != tx_by_seq[y[3]][1])
        if y[0] != x[0] + 1:
            continue
        t = tx_by_seq[x[3]]
        r = candidate(x[3])
        low, high = bounds(y[1], y[6], r[1])
        if low >= LIMIT:
            residual.append(y[0])
        elif high >= LIMIT:
            uncertain.append(y[0])
        if y[0] not in old_ids:
            continue
        nxt = tx_by_seq[x[3] + 1]
        source = rx_by_seq[t[1]]
        following = rx_by_seq[r[0] + 1]
        require(following[17] > t[5], "newer frame already available")
        details.append(
            {
                "tick": y[0],
                "prior_command": x[3],
                "original_frame": t[1],
                "latest_frame": r[0],
                "original_callback_to_lock_ns": source[17] - source[16],
                "original_lock_to_dispatch_ns": t[5] - source[17],
                "latest_lock_to_dispatch_ns": t[5] - r[17],
                "following_callback_minus_dispatch_ns": following[16] - t[5],
                "following_lock_minus_dispatch_ns": following[17] - t[5],
                "next_dispatch_gap_ns": nxt[5] - t[5],
                "next_after_prior_lock_ns": nxt[5] - x[17],
                "new_age_bounds_us": [low, high],
            }
        )
    require(
        set(residual) <= old_ids and len(details) == len(old_ids), "expiry mismatch"
    )
    return {
        "run": name,
        "direct_takes": report["direct"],
        "changed": changed,
        "unadvanced_direct": repeated,
        "excluded_pairs": len(report["missing"]) * 2,
        "details": details,
        "residual": residual,
        "uncertain": uncertain,
    }


if __name__ == "__main__":
    print(json.dumps([run(name) for name in PINS]))
