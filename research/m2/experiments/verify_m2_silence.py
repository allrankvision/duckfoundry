"""Independently reconstruct deadlines from simulated 64-tick input windows."""

import argparse
from collections import Counter
from pathlib import Path


def rows(path):
    it = iter(map(int, path.read_text().split()))
    edge, base = next(it), next(it)
    prev_sample = prev_check = source = base
    active = False
    ticks = []
    for tick in range(3000, 3064):
        _, _, sample, check, count = (next(it) for _ in range(5))
        old = source
        for _ in range(count):
            _, _, _, source = (next(it) for _ in range(4))
            active = True
        handoff = min(prev_check + 20001, old + 75000, sample + 20001, source + 75000)
        if tick > 3000 and ticks[-1][2]:
            handoff = min(handoff, prev_sample + 20001)
        ticks.append((sample, check, active, source, handoff))
        prev_sample, prev_check = sample, check
    if next(it, None) is not None:
        raise ValueError("extra input")
    return edge, base, ticks


def review(path, output):
    edge, base, ticks = rows(path)
    with output.open() as stream:
        for i, (sample, start, active, source, old) in enumerate(ticks):
            if not active or start >= edge:
                continue
            due = source + 75000
            extra = sum(check < due for _, check, *_ in ticks[i + 1 :])
            if ticks[-1][1] <= due:
                raise ValueError("short window")
            for phase in range(100):
                for mode, deadline in enumerate(
                    (due, old, min(sample + 20001, due), old)
                ):
                    observed = (
                        deadline + (base + phase - deadline) % 100
                        if mode != 3
                        else start + 100000
                    )
                    expected = (
                        3000 + i,
                        phase,
                        mode,
                        start,
                        source,
                        old,
                        deadline,
                        observed,
                        extra if mode == 0 else 0,
                        int(mode != 3),
                    )
                    actual = tuple(map(int, stream.readline().split()))
                    if expected != actual:
                        raise ValueError((path, expected, actual))
            yield extra
        if stream.readline():
            raise ValueError("extra result")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("windows", nargs="+", type=Path)
    args = parser.parse_args()
    hist = Counter()
    for path in args.windows:
        hist.update(review(path, args.output / (path.name + ".out")))
    if not hist:
        raise ValueError("no active ticks")
    print(sum(hist.values()), sorted(hist.items()))
