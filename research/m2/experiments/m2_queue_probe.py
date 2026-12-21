"""Local shadow only. Observe Bridge queue operations without replacing dispatch."""

import json
import sys
import time
from pathlib import Path
from unittest.mock import patch

import m2_c3_stream as stream
from m2_luwu_concurrent import check

clock = time.monotonic_ns
ORDER = ("plain", "packed")


def observe(q, records):
    # Queue holds its mutex through _put, notify and _get. A waiting worker
    # may already be running or busy. Notify is not proof of a wakeup.
    put, get, notify = q._put, q._get, q.not_empty.notify
    pending = {}

    def push(item):
        put(item)
        if item and item[1] == "duck_state":
            records.append([q._qsize(), clock()])
            pending[id(item)] = records[-1]

    def signal(*args, **kwargs):
        result = notify(*args, **kwargs)
        if records and len(records[-1]) == 2:
            records[-1].append(clock())
        return result

    def pop():
        stamp = clock()
        item = get()
        if item and item[1] == "duck_state":
            pending.pop(id(item)).append(stamp)
        return item

    q._put, q._get, q.not_empty.notify = push, pop, signal


def worker(root, output, mode):
    import m2_ring_load as trial

    records = []
    original = stream.Ingress.install

    def install(self, conn, link):
        original(self, conn, link)
        d = conn._dispatcher
        start = d.start

        def launch():
            start()
            observe(d._queue, records)

        d.start = launch

    with patch.object(stream.Ingress, "install", install):
        trial.worker(root, output, mode)
    path = output / "record.json"
    data = json.loads(path.read_bytes())
    data["queue_stamps"] = records
    split(data)
    path.write_text(json.dumps(data))


def split(data):
    records = data["queue_stamps"]
    rows = []
    previous = 0
    for raw, (depth, put, signal, pop) in zip(data["rx"], records, strict=True):
        seq, _, _, _, start, _, _, begin, _, done = raw
        check(
            depth >= 1
            and start <= put <= signal <= pop <= begin <= done
            and previous <= pop,
            "dispatch order",
        )
        busy = max(0, previous - signal)
        rows.append(
            {
                "frame": seq,
                "depth": depth,
                "total": begin - start,
                "to_put": put - start,
                "notify": signal - put,
                "until_previous_return": busy,
                "after_notify": pop - signal - busy,
                "enter": begin - pop,
            }
        )
        previous = done
    return rows


def report(folder):
    import m2_ring_review as review
    from m2_luwu_concurrent import summary

    tree = stream.slot.host_pair()["lite"]
    for i, mode in enumerate(ORDER):
        root = folder / f"{i}-{mode}"
        report = review.audit(root, mode, tree)
        data = json.loads((root / "run.json").read_bytes())
        rows = split(data)
        maximum = max(rows, key=lambda r: r["total"])
        check(maximum["frame"] == report["queue"]["frame"], "wrong peak")
        report["peak_ns"] = maximum
        report["depth_max"] = max(r["depth"] for r in rows)
        report["stages_us"] = {
            k: summary([r[k] for r in rows])
            for k in maximum
            if k not in ("frame", "depth")
        }
        yield report


if __name__ == "__main__":
    folder = Path(sys.argv[1])
    if len(sys.argv) == 2:
        folder.mkdir()
        for i, mode in enumerate(ORDER):
            stream.run(
                folder / f"{i}-{mode}",
                "lite",
                False,
                measure=True,
                storage=mode + "+queue",
            )
    else:
        check(sys.argv[2:] == ["--review"], "arguments")
    print(json.dumps(list(report(folder)), sort_keys=True))
