"""Bracket reliable DATA not yet counted by countingStream at Link.Stats().

A single uninterrupted Router instance and one reliable generation are
required. No inference about the port, per-segment ACKs or physical output.
"""

from bisect import bisect_left, bisect_right
from itertools import accumulate, pairwise

if __package__:
    from .m2_ack_path import records
    from .m2_host_timing import require
else:
    from m2_ack_path import records
    from m2_host_timing import require


def bounds(samples):
    """Ordered non-overlapping get() calls. Previous streams may add a constant
    to rx_bytes. A Link.Read can finish before countingStream adds its bytes.
    """
    require(len(samples) >= 2, "insufficient observations")
    low = 0
    require(len(samples[0]) == 8, "counter shape")
    high = samples[0][4]
    end = read = accepted = frames = 0
    for index, row in enumerate(samples):
        require(
            len(row) == 8 and all(type(v) is int and 0 <= v < 2**64 for v in row),
            "counter type",
        )
        ordinal, begin, finish, session, r, a, f, total = row
        require(
            ordinal == index
            and end <= begin <= finish
            and session > 0
            and session == samples[0][3]
            and total >= a
            and total - a == samples[0][7] - samples[0][5],
            "generation",
        )
        require(
            r >= read
            and a >= accepted
            and f >= frames
            and (f != frames or a == accepted),
            "counter regression",
        )
        low = max(low, r - a)
        end, read, accepted, frames = finish, r, a, f
    require(low <= high, "impossible stream origin")
    # For constant previous-stream contribution B, the number counted at
    # the link snapshot is between R_i-B and R_(i+1)-B inclusive.
    return [
        (max(0, row[5] - nxt[4] + low), row[5] - row[4] + high)
        for row, nxt in pairwise(samples)
    ]


def review(blob):
    """Check local same-clock fixture against independent per-segment events.
    Only this fixture starts both counters at zero and negotiates 256 B.
    """
    go = records(blob, {"snapshot", "statcount", "accepted", "drain", "ingress"})
    samples = go["snapshot"]
    require(
        go["statcount"] == [(len(samples),)]
        and samples
        and samples[0][3:] == (1, 0, 0, 0, 0),
        "snapshot coverage",
    )
    intervals = bounds(samples)
    incoming = go["accepted"]
    drains = go["drain"]
    require(
        incoming and drains and len(incoming) == len(go["ingress"]),
        "no segment witness",
    )
    at = [r[2] for r in incoming]
    prefix = list(accumulate((r[1] for r in incoming), initial=0))
    taken = [r[1] for r in drains]
    consumed = list(accumulate((r[3] for r in drains), initial=0))
    prefixes = set(consumed)
    evidence = []
    for i, (_, begin, end, _, read, accepted, frames, _) in enumerate(samples):
        require(
            bisect_left(at, begin) <= frames <= bisect_right(at, end)
            and prefix[frames] == accepted,
            "different acceptance prefix",
        )
        require(
            read in prefixes
            and consumed[max(0, bisect_left(taken, begin) - 1)]
            <= read
            <= consumed[bisect_right(taken, end)],
            "different read prefix",
        )
        if i == len(intervals):
            break
        lo, hi = intervals[i]
        # Receiver and drain timestamps are inside the Link lock. At the
        # snapshot the last completed drain can precede the counter update.
        min_taken = consumed[bisect_left(taken, begin)]
        max_taken = consumed[bisect_right(taken, end)]
        require(
            0 <= lo <= hi and accepted - min_taken <= hi, "inconsistent upper bound"
        )
        evidence.append(
            {
                "begin_ns": begin,
                "end_ns": end,
                "low": lo,
                "high": hi,
                "buffer_min": max(0, accepted - max_taken),
                "buffer_max": accepted - min_taken,
            }
        )
    return evidence
