"""Check delayed delivery against the original paired simulated DISARM records."""

import argparse
import csv
from collections import Counter
from pathlib import Path
from tempfile import TemporaryDirectory

import m2_owner_window as owner

require = owner.require


def review(stream, first, rows, due):
    previous = None
    for i, (*_, check, packets) in enumerate(rows):
        if check >= due:
            break
        if not packets:
            continue
        ((arrival, cmd, frame, source),) = packets
        require(
            cmd > 0
            and 2999 <= frame < 3000 + i
            and source == (first if frame == 2999 else rows[frame - 3000][2]),
            "source",
        )
        prior = previous
        previous = source
        if prior is None:
            continue
        old = prior + 75000
        require(
            prior < source <= arrival <= check < old and i + 8 < len(rows), "prefix"
        )
        for delay in range(9):
            j = i + delay
            rx = rows[j - 1][3] + 1 if delay else arrival
            require(rx <= rows[j][1], "delivery after pick")
            received = rx < old
            adopted = rows[j][3] < old
            edge = source + 75000 if adopted else old
            times = [r[3] for r in rows[i:] if r[3] < edge]
            checks = [r[3] for r in rows[i:] if r[3] < old]
            require(
                rows[-1][3] > edge and rows[j][2] != old and rows[j][3] != old,
                "unsupported tie",
            )
            for phase in range(100):
                # An immediate revoke may precede the first timer witness
                # after the preceding completion. Its earlier cap still binds.
                revoke_edge = min(old, rows[i - 1][2] + 20001)
                prev_check = rows[i - 1][3]
                witness = prev_check + 1 + (first + phase - prev_check - 1) % 100
                if witness > arrival:
                    bases = [p[3] for r in rows[: i - 1] for p in r[-1]]
                    prior_check = rows[i - 2][3] if i >= 2 else first
                    revoke_edge = min(
                        revoke_edge,
                        prior_check + 20001,
                        rows[i - 2][2] + 20001 if bases else prior_check + 20001,
                        (bases[-1] if bases else first) + 75000,
                    )
                callback = edge + (first + phase - edge) % 100
                stop = min(
                    [callback]
                    + [r[2] for r in rows[i:] if r[2] >= edge]
                    + ([rx] if rx >= edge else [])
                )
                for revoke in (False, True):
                    values = tuple(map(int, stream.readline().split()))
                    expected = (i, delay, phase, revoke)
                    if revoke:
                        # Abort is injected at the original arrival, before publication.
                        expected += (
                            0,
                            0,
                            0,
                            0,
                            revoke_edge,
                            arrival,
                        )
                    else:
                        expected += (
                            received,
                            adopted,
                            len(times),
                            times[-1] if times else 0,
                            edge,
                            stop,
                        )
                    require(values == expected, f"{values} != {expected}")
            yield (
                delay,
                received,
                adopted,
                edge - old,
                len(times) - len(checks),
                edge - arrival,
            )
    require(not stream.readline(), "unexpected rows")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("folders", nargs="+", type=Path)
    args = parser.parse_args()
    with TemporaryDirectory() as tmp:
        exe = Path(tmp) / "replay"
        owner.timer.replay.build(exe)
        records = []
        for index, folder in enumerate(args.folders):
            raw = {}
            owner.review(exe, folder, expiry=raw)
            target = args.output / f"{index}.in.out"
            if not raw:
                require(not target.exists(), "unexpected window")
                continue
            original = f"{raw['due']} " + owner.timer.replay.batch_input(
                raw["first"], raw["rows"]
            )
            require(target.with_suffix("").read_text() == original, "input changed")
            with target.open() as stream:
                records.extend(review(stream, raw["first"], raw["rows"], raw["due"]))
    require(
        records
        and len(records) * 200
        == sum(len(f.read_bytes().splitlines()) for f in args.output.glob("*.in.out")),
        "coverage",
    )
    print("cases", len(records) * 200)
    print("delay, received, adopted", sorted(Counter(r[:3] for r in records).items()))
    print("extra submissions", sorted(Counter(r[4] for r in records).items()))
    print("extension", min(r[3] for r in records if r[2]), max(r[3] for r in records))
    print("max since simulated cutoff", max(r[5] for r in records))
    with (args.output / "summary.csv").open("w") as f:
        writer = csv.writer(f)
        writer.writerow(
            ("delay", "received", "adopted", "extension_us", "extra", "until_edge_us")
        )
        writer.writerows(records)


if __name__ == "__main__":
    main()
