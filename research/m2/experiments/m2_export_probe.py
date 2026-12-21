"""Offline A/B of archived passive-tail work against a periodic host probe.

Static status and immutable archived rows stand in for the controller. No API,
network, driver, live policy, or hardware. Durations are host nanoseconds.
"""

import ast
import hashlib
import json
import sys
import threading
import time
from itertools import islice, pairwise
from pathlib import Path
from types import FunctionType, SimpleNamespace

ROOT = Path(__file__).resolve().parents[1] / "runs"
CLOCK = time.perf_counter_ns
MS = 1_000_000


def pinned(path, digest):
    data = path.read_bytes()
    if hashlib.sha256(data).hexdigest() != digest:
        raise ValueError("unexpected archive")
    return data


def compact(data):
    return json.dumps(
        data, ensure_ascii=False, allow_nan=False, separators=(",", ":")
    ).encode()


def archive():
    path = ROOT / "m2-controller-20261218-link-charged/stock-src/posture_cockpit.py"
    source = pinned(
        path, "8208d30747684b50f202ceab74a6bdc98295f6beca3187a679047ceabcf532fa"
    )
    windows = pinned(
        ROOT / "m2-goal-p0return-20261220/stock/baseline/windows.jsonl",
        "a053a19353a7baaf8054afb8b4fe15583515e37bc92adf875d605ee360eb0614",
    )
    # Compile only this pinned local function. Timestamp statement boundaries.
    (fn,) = [
        n
        for n in ast.walk(ast.parse(source))
        if isinstance(n, ast.FunctionDef) and n.name == "idle_window"
    ]
    body = []
    for stmt in fn.body:
        if isinstance(stmt, ast.With):
            stmt.body.insert(0, ast.parse("mark('locked')").body[0])
        if isinstance(stmt, ast.For):
            body.append(ast.parse("mark('released')").body[0])
        if isinstance(stmt, ast.Return):
            body.append(ast.parse("mark('project')").body[0])
        body.append(stmt)
    fn.body = body
    return compile(ast.Module([fn], type_ignores=[]), str(path), "exec").co_consts[0], [
        json.loads(line) for line in windows.splitlines()
    ]


def exporter(code, snap, lock):
    marks = {}

    def mark(key):
        marks[key] = CLOCK()

    def response(content):
        mark("encode")
        result = compact(content)
        mark("encoded")
        return result

    raw = snap["raw"]
    setup = snap["setup"]
    ctrl = SimpleNamespace(
        lock=lock,
        mode=raw["mode"],
        arm_pending=raw["arming"],
        status=lambda: raw,
        trace_events=setup["events"],
        feedback_gaps=snap["recent_gaps"],
        trace_session=setup["session"],
    )
    env = {
        "controller": ctrl,
        "mark": mark,
        "islice": islice,
        "JSONResponse": response,
        "HTTPException": ValueError,
    }
    window = FunctionType(code, env)

    def run():
        marks.clear()
        mark("request")
        result = window(12000000, 1280, 6000)
        mark("done")
        return result, marks.copy()

    return run


def until(deadline):
    while (left := deadline - CLOCK()) > 0:
        time.sleep(left / 1e9)


def probe(lock, ready, stop, rows):
    due = CLOCK()
    while not stop.is_set():
        until(due)
        awake = CLOCK()
        with lock:
            acquired = CLOCK()
        rows.append((due, awake, acquired))
        ready.set()
        # Never replay overdue ticks as a burst.
        due += ((acquired - due) // MS + 1) * MS


def trial(exports, lock, mid):
    ready, stop = threading.Event(), threading.Event()
    rows = []
    thread = threading.Thread(target=probe, args=(lock, ready, stop, rows))
    thread.start()
    try:
        if not ready.wait(2):
            raise RuntimeError("probe did not start")
        begin = CLOCK()
        until(begin + 500 * MS)
        middle = exports[0]() if mid else None
        end = begin + 1000 * MS
        until(end)
        last = exports[1]()
        until(last[1]["done"] + 100 * MS)
    finally:
        stop.set()
        thread.join()
    if (
        not rows
        or rows[-1][0] <= last[1]["done"]
        or (middle and middle[1]["done"] >= end)
    ):
        raise RuntimeError("incomplete trial")
    return {
        "begin": begin,
        "end": end,
        "middle": middle[1] if middle else None,
        "last": last[1],
        "rows": rows,
    }


def measures(t):
    rows = t["rows"]
    if (
        not rows
        or rows[0][0] > t["begin"]
        or rows[-1][0] <= t["last"]["done"] + 50 * MS
    ):
        raise ValueError("uncovered interval")
    for i, (due, awake, held) in enumerate(rows):
        if not due <= awake <= held or (
            i and not rows[i - 1][2] < due <= rows[i - 1][2] + MS
        ):
            raise ValueError("probe order")

    def peaks(start, end):
        group = [
            (awake - due, held - awake)
            for due, awake, held in rows
            if start <= due < end
        ]
        return [max(column) / MS for column in zip(*group, strict=True)]

    def stages(m):
        points = [
            m[k]
            for k in (
                "request",
                "locked",
                "released",
                "project",
                "encode",
                "encoded",
                "done",
            )
        ]
        if points != sorted(points):
            raise ValueError("phase order")
        return [(y - x) / MS for x, y in pairwise(points)]

    last = t["last"]
    if last["request"] < t["end"]:
        raise ValueError("early final read")
    m = t["middle"]
    result = {
        "window": peaks(t["begin"], t["end"]),
        "final": peaks(last["request"], last["done"] + 50 * MS),
        "final_phases": stages(last),
    }
    if m:
        if not t["begin"] <= m["request"] <= m["done"] < t["end"]:
            raise ValueError("overlap")
        result["phases"] = stages(m)
        due, awake, _ = max(
            (r for r in rows if t["begin"] <= r[0] < t["end"]),
            key=lambda r: r[1] - r[0],
        )
        result["overlap_ms"] = (
            max(0, min(m["encoded"], awake) - max(m["encode"], due)) / MS
        )
    return result


def main():
    code, snaps = archive()
    lock = threading.RLock()
    exports = [exporter(code, s, lock) for s in snaps]
    for run, snap in zip(exports, snaps, strict=True):
        if run()[0] != compact(snap):
            raise ValueError("output mismatch")
    for mid in (False, True, True, False) * 6:
        print(json.dumps(trial(exports, lock, mid)), flush=True)


if __name__ == "__main__":
    print(sys.version, file=sys.stderr)
    main()
