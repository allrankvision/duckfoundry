"""Offline only, one uninterrupted, checked, non-wrapping DISARM epoch.

The first send time of a command echoed in a frame precedes its sampling.
Use only previous and present anchors. A bound covers the chosen host instant,
never wire completion on MCU, actuation or safety.
"""

import json
from collections import deque

from m2_archive_clock import PAD_NS, audit
from m2_historical_lineage import ROOT, analyze, read_window, require

# Conditional lower clock rate. A us of MCU time lasts >= 950 host ns.
MIN_NS = 950
LIMIT = 75000


class Ceiling:
    def __init__(self):
        self.q = deque()
        self.previous = None

    def observe(self, sample, echo, submit, decoded):
        require(
            all(type(x) is int and x > 0 for x in (sample, echo, submit, decoded))
            and submit <= decoded,
            "invalid echo",
        )
        if self.previous:
            m, e, s, d = self.previous
            require(
                sample > m
                and decoded > d
                and ((echo == e and submit == s) or (echo > e and submit > s)),
                "epoch discontinuity",
            )
        self.previous = sample, echo, submit, decoded
        # Lower bound on host time H(sample) = submit + rate*(sample-anchor)
        # minus pad and one MCU us. Retain only nondominated anchors.
        x = submit - MIN_NS * sample
        while self.q and self.q[0][0] < sample - 500000:
            self.q.popleft()
        while self.q and self.q[-1][1] <= x:
            self.q.pop()
        self.q.append((sample, x))
        return self.q[0][1] + MIN_NS * (sample - 1) - PAD_NS


def age_us(at, lower):
    if lower is None:
        return None
    require(
        type(at) is int and type(lower) is int and at + PAD_NS >= lower,
        "invalid instant",
    )
    return (at + PAD_NS - lower + MIN_NS - 1) // MIN_NS


def history(label):
    batch = "19-p0-rt" if label == "rt01" else "19-p0-rt02"
    folder = ROOT / ("m2-controller-202612" + batch) / "probe01"
    audit(folder, label)
    rx, tx, w = read_window(batch)
    analyze(rx, tx, w)
    table = {t[0]: t for t in tx}
    model = Ceiling()
    starts = {}
    for r in rx:
        n, stamp, _, echo = r[:4]
        if w[5] <= n <= w[6]:
            prior = table[echo]
            require(prior[1] < n and prior[3] == 0, "invalid prior")
            starts[n] = (
                model.observe(stamp, echo, prior[5], r[16]),
                prior[5] - PAD_NS,
                r[16],
                echo,
            )
    summary = {}
    for name in ("echo", "propagated"):
        values = []
        for t in tx:
            if not w[7] - w[4] < t[0] <= w[7] or t[1] not in starts:
                continue
            propagated, direct, decoded, echo = starts[t[1]]
            require(t[5] >= decoded and t[0] > echo, "not causal")
            bound = propagated if name == "propagated" else direct
            values.append((age_us(t[5], bound), age_us(t[6], bound), t[0], t[1], echo))
        require(len(values) == 89999, "window")
        ranked = sorted(values)
        summary[name] = {
            "n": len(values),
            "start_p99_us": ranked[(len(values) * 99 - 1) // 100][0],
            "max_start_us": ranked[-1][0],
            "max_end_us": max(r[1] for r in values),
            "unknown_at_start": sum(r[0] >= LIMIT for r in values),
            "unknown_at_end": sum(r[1] >= LIMIT for r in values),
            "worst_start": ranked[-1],
            "prior_gap": next(
                (r for r in values if label == "rt02" and r[3] == 157154), None
            ),
        }
    return summary


def synthetic():
    out = {}
    for case in ("immediate", "constant", "step", "ramp", "return_pause"):
        model = Ceiling()
        old = unresolved = miss = 0
        for i in range(400):
            sample = 10000 * (i + 1)
            t = 1000000000 + 1000 * sample
            lag = {
                "immediate": 0,
                "constant": 100000000,
                "step": 100000000 if i >= 100 else 0,
                "ramp": min(100000000, i * 500000),
                "return_pause": 0,
            }[case]
            # Independently numbered virtual probes every 20 ms, submitted
            # 8 ms before the sampled echo. A paused reverse path repeats it.
            echo = min(50, i // 2 + 1) if case == "return_pause" else i // 2 + 1
            prior = 1002000000 + (echo - 1) * 20000000
            lower = model.observe(sample, echo, prior, t + lag)
            if i % 2:
                continue
            now = t + lag + 1000000
            actual = (now - t) // 1000
            ceiling = age_us(now, lower)
            require(ceiling >= actual, "underestimated age")
            old += actual >= LIMIT
            unresolved += ceiling >= LIMIT
            miss += actual >= LIMIT and ceiling < LIMIT
        out[case] = {"old": old, "not_proven": unresolved, "old_called_fresh": miss}
    return out


if __name__ == "__main__":
    print(
        json.dumps(
            {
                "history": {k: history(k) for k in ["rt01", "rt02"]},
                "virtual": synthetic(),
                "hardware_clearance": False,
            },
            indent=2,
        )
    )
