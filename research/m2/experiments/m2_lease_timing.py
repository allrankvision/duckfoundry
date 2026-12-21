"""Compare the exact single-file M2 build against its stock tree in isolated workers."""
import argparse
import json
import subprocess
import sys
from collections import defaultdict
from pathlib import Path

import m2_lease_candidate as build
import m2_luwu_concurrent as replay
import m2_luwu_concurrent_review as audit

LITE = "fc89fafddfab12dd48874d431a34d7fd3f566464e36e48a14f934b11da470427"
ORDER = (("full", "lite"), ("lite", "full"), ("lite", "full"), ("full", "lite"))


def sources(arm, *, instrument=False):
    build.require(arm in ("full", "lite"), "unsupported comparison")
    data = build.originals()
    if arm == "lite":
        data[build.ACCESS] = build.candidate(data[build.ACCESS])
        build.require(build.sha(data[build.ACCESS]) == LITE, "candidate drift")
    if instrument:
        from m2_policy_window import instrument_run
        data["controller.py"] = instrument_run(data["controller.py"])
    return data


def materialize(root, arm, *, instrument=False):
    data = sources(arm, instrument=instrument)
    pins = build.inventory(data)
    root.mkdir()
    for k, v in data.items():
        (root / k).write_bytes(v)
    build.verify(root, pins)
    return pins


def overlap(locks, cut, end):
    """Intersect the timed entry interval with earlier observed hold spans.

    The meter brackets Python bookkeeping too. An empty intersection does
    not prove that the native lock was free or that this task was scheduled.
    """
    totals = defaultdict(int)
    hits = count = 0
    worst = None
    for i, (role, start, acquired, _) in enumerate(locks):
        if role != "MainThread" or not cut <= start < end:
            continue
        count += 1
        parts = defaultdict(int)
        j = i-1
        while j >= 0 and locks[j][3] > start:
            name, _, lo, hi = locks[j]
            build.require(lo <= hi <= acquired, "out-of-order holds")
            ns = hi-max(start, lo)
            if ns:
                parts[name] += ns
                totals[name] += ns
            j -= 1
        hits += bool(parts)
        if worst is None or acquired-start > worst["entry_ns"]:
            worst = dict(entry_ns=acquired-start, start=start, overlap_ns=dict(parts),
                         previous_end=locks[i-1][3] if i else None)
    build.require(count, "empty lock evidence")
    return dict(count=count, intersected=hits, overlap_ns=dict(totals), worst=worst)


def review(root, ticks):
    replay.rows(ticks)
    out = {}
    for arm in ORDER[0]:
        pins = build.inventory(sources(arm))
        pooled, paired = defaultdict(list), []
        for block in range(len(ORDER)):
            folder = root/f"{block}-{arm}"
            log = folder.with_suffix(".log").read_text()
            build.require("[motion-access]" not in log and "[speech-mouth]" not in log
                          and "Exception in thread" not in log, "worker exception")
            streams, r = audit.verify(folder, arm, ticks, pins)
            locks = audit.parse(folder, "locks")
            streams["speech_held"] = [end-start for role, _, start, end in locks
                                      if role == "speech-mouth50" and r["cut"] <= start < r["end"]]
            for key, values in streams.items():
                build.require(values, "empty series")
                pooled[key].extend(values)
            paired.append(dict(p99_us={k: replay.summary(v)["p99"] for k, v in streams.items()},
                               entry=overlap(locks, r["cut"], r["end"]),
                               missed=r["missed_whole_run"], inferred=r["inferred"],
                               submitted=r["disarm"], warm=r["metrics"]["warm_count"]))
        out[arm] = dict(us={k: replay.summary(v) for k, v in pooled.items()},
                        pairs=paired, closer14=sum(x<14_000_000 for x in pooled["interval"]),
                        over75=sum(x>=75_000_000 for x in pooled["source"]),
                        missed=sum(p["missed"] for p in paired))
    return dict(arms=out, ticks=ticks, order=ORDER, hardware_clearance=False)


def run(root, ticks):
    replay.rows(ticks)
    root.mkdir()
    for block, order in enumerate(ORDER):
        for arm in order:
            path = root / f"{block}-{arm}"
            worker = ("import sys; sys.path.insert(0,sys.argv[1]); from pathlib import Path; "
                      "from m2_luwu_concurrent import measure; "
                      "measure(Path(sys.argv[2]),sys.argv[3],int(sys.argv[4]),standalone=True)")
            with path.with_suffix(".log").open("xb") as log:
                subprocess.run([sys.executable, "-I", "-B", "-c", worker,
                                str(Path(__file__).resolve().parent), path, arm, str(ticks)],
                               stdout=log, stderr=subprocess.STDOUT, check=True,
                               timeout=ticks*.01+25)
    return review(root, ticks)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("root", type=Path)
    p.add_argument("--ticks", type=int, default=2004)
    p.add_argument("--review", action="store_true")
    args = p.parse_args()
    print(json.dumps((review if args.review else run)(args.root, args.ticks), indent=2))
