"""C3-only offline comparison of two pinned readers of the immutable trace.

Take one bounded snapshot under lock. Decode immutable bytes after leaving
the lock, preserve passthrough dictionaries exactly as the deque reader did.
Never import or execute a launcher or an HTTP server.
"""

import ast
import gc
import json
import sys
import textwrap
import threading
import time
from collections import deque
from itertools import islice
from pathlib import Path
from types import FunctionType, SimpleNamespace

from m2_c3_stream import slot
from m2_luwu_concurrent import check, summary
from m2_luwu_host import replace_once
from m2_ring_load import same
from m2_trace_ring import Ring, unpack

PINS = {
    "cycle_trace": "6b2c855b92a494e424305d707ccaae8b8b93673efcbf9782a9e5cf9bceef1571",
    "idle_window": "13fa1715cc8cf7e492ed4cea5887f3a7d0fd2390517b130324385b57d157bdf3",
}
ARMS = ("deque", "locked", "deferred")


def snapshot(events, scan=None):
    if type(events) is not Ring:
        raise TypeError("compact trace required")
    data = events._data
    if scan is None:
        return tuple(data)
    return tuple(islice(reversed(data), scan))


def readers(files, deferred):
    # The cockpit has a fresh per-build verifier outside idle_window.
    # Pin and compile only the exact reader bodies.
    def pinned(filename, name):
        text = files[filename].decode()
        (node,) = [
            n
            for n in ast.walk(ast.parse(text))
            if isinstance(n, ast.FunctionDef) and n.name == name
        ]
        part = "\n".join(text.splitlines()[node.lineno - 1 : node.end_lineno])
        check(
            not node.decorator_list
            and slot.builds.build.sha(part.encode()) == PINS[name],
            "reader changed",
        )
        return part

    ctrl = pinned("controller.py", "cycle_trace")
    cockpit = pinned("posture_cockpit.py", "idle_window")
    if deferred:
        ctrl = replace_once(
            ctrl,
            "            return dict(schema=1, session=self.trace_session, cycle=self.trace_cycle,",
            "            result = dict(schema=1, session=self.trace_session, cycle=self.trace_cycle,",
        )
        ctrl = replace_once(
            ctrl,
            "events=list(self.trace_events))",
            "events=snapshot(self.trace_events))\n        result['events'] = list(map(unpack, result['events']))\n        return result",
        )
        cockpit = replace_once(
            cockpit,
            "tail = list(islice(reversed(controller.trace_events), scan))",
            "tail = map(unpack, snapshot(controller.trace_events, scan))",
        )

    def compile_one(source, name):
        (node,) = [
            n
            for n in ast.walk(ast.parse(textwrap.dedent(source)))
            if isinstance(n, ast.FunctionDef) and n.name == name
        ]
        check(not node.decorator_list, "decorated reader")
        return compile(ast.Module([node], type_ignores=[]), name, "exec").co_consts[0]

    return compile_one(ctrl, "cycle_trace"), compile_one(cockpit, "idle_window")


class Meter:
    def __init__(self):
        self.lock = threading.RLock()
        self.held = False
        self.span = None

    def __enter__(self):
        self.lock.acquire()
        self.held = True
        self.begin = time.monotonic_ns()

    def __exit__(self, *args):
        self.span = time.monotonic_ns() - self.begin
        self.held = False
        self.lock.release()


def restore(data):
    for row in data["events"]:
        for key in data["types"][row["kind"]]:
            row[key] = tuple(row[key])
    return data


def bind(code, data, arm):
    rows = data["events"]
    events = deque(maxlen=6000)
    if arm != "deque":
        events = Ring(events)
    for row in rows:
        events.append(row)
    latest = next(r for r in reversed(rows) if r["kind"] == "feedback")
    raw = {
        "mcu_seq": latest["seq"],
        "motors": data["motor_ids"],
        "enabled": False,
        "arming": False,
    }
    c = SimpleNamespace(
        lock=Meter(),
        mode="shadow",
        arm_pending=False,
        status=lambda: raw,
        trace_events=events,
        feedback_gaps=[],
        trace_session=data["session"],
        trace_cycle=data["cycle"],
    )
    env = {
        "controller": c,
        "MOTOR_IDS": data["motor_ids"],
        "POLICY_IDS": data["policy_ids"],
        "JSONResponse": lambda content: content,
        "HTTPException": ValueError,
        "islice": islice,
        "snapshot": snapshot,
        "unpack": unpack,
    }
    cycle, window = (FunctionType(fn, env) for fn in code)
    return c, {"cycle": lambda: cycle(c), "idle": lambda: window(12000000, 1280, 6000)}


def bench(data):
    files = slot.host_pair()["lite"]
    original = readers(files, False)
    candidate = readers(files, True)
    arms = {
        name: bind(candidate if name == "deferred" else original, data, name)
        for name in ARMS
    }
    check(
        len(data["events"]) == 6000
        and all(type(x) is bytes for x in arms["locked"][0].trace_events._data),
        "expected full ring",
    )
    times = {}
    for task in ("cycle", "idle"):
        reference = arms["deque"][1][task]()
        if task == "cycle":
            check(
                same(reference, {k: v for k, v in data.items() if k != "types"}),
                "cycle mismatch",
            )
        for i in range(12):
            order = ARMS if (i // 3) % 2 == 0 else ARMS[::-1]
            for name in order[i % 3 :] + order[: i % 3]:
                c, fns = arms[name]
                gc.collect(2)
                c.lock.span = None
                start = time.monotonic_ns()
                output = fns[task]()
                end = time.monotonic_ns()
                check(
                    same(reference, output) and 0 < c.lock.span <= end - start,
                    "reader result",
                )
                times.setdefault(task + "_" + name, []).append(
                    [c.lock.span, end - start]
                )
                del output
    return {
        "ns": times,
        "us": {
            k: {"lock": summary([x for x, _ in v]), "total": summary([y for _, y in v])}
            for k, v in times.items()
        },
        "hardware_clearance": False,
    }


if __name__ == "__main__":
    print(
        json.dumps(
            bench(restore(json.loads(Path(sys.argv[1]).read_bytes()))), sort_keys=True
        )
    )
