"""Isolated C3 Bridge timing. No device transport, firmware or control changes."""

import json
import struct
import sys
import threading
import time
from array import array
from pathlib import Path
from unittest.mock import patch

import m2_c3_stream as stream
import m2_ring_load as trial
from m2_luwu_concurrent import check

wall = time.monotonic_ns
cpu = time.thread_time_ns
ORDER = ("plain", "packed", "calibrate")
# Even sources, spaced apart. No extra wait in either natural run.
FAULTS = {
    10020: "held",
    10420: "sleep",
    10820: "work",
    11220: "held",
    11620: "sleep",
    12020: "work",
}
FIELDS = [
    "seq",
    "depth",
    "waiting",
    "put",
    "notify",
    "lo",
    "hi",
    "wait",
    "resume",
    "acquired",
    "pop",
    "reader_cpu",
    "release_cpu",
    "wait_cpu",
    "resume_cpu",
    "acquired_cpu",
    "pop_cpu",
    "writer",
    "reader",
]


def sequence(item):
    if item and item[1] == "duck_state":
        return struct.unpack_from("<I", item[3][0], 8)[0]
    return 0


def delay(kind):
    if kind == "work":
        end = cpu() + 12_000_000
        while cpu() < end:
            pass
    elif kind in ("sleep", "held"):
        time.sleep(0.012)


def observe(q, rows, faults):
    """One Bridge reader and one dispatcher. Stamp both sides of the *real*
    lock release. Never subtract CPU clocks of two different threads.
    """
    put, get = q._put, q._get
    signal = q.not_empty.notify
    restore, save = q.not_empty._acquire_restore, q.not_empty._release_save
    full = q.not_full
    pushed = popped = 0
    pending = None
    wait = wait_cpu = 0
    resumed = resume_cpu = acquired = acquired_cpu = 0

    class Release:
        def __getattr__(self, name):
            return getattr(full, name)

        def __enter__(self):
            return full.__enter__()

        def __exit__(self, *args):
            nonlocal pending
            row = pending
            pending = None
            if row is None:
                return full.__exit__(*args)
            if faults.get(row[0]) == "held":
                delay("held")
            row[12] = cpu()
            row[5] = wall()
            result = full.__exit__(*args)
            row[6] = wall()
            return result

    def push(item):
        nonlocal pending, pushed
        put(item)
        seq = sequence(item)
        if seq:
            row = rows[pushed]
            row[0] = seq
            row[1] = q._qsize()
            row[2] = len(q.not_empty._waiters)
            row[3] = wall()
            row[11] = cpu()
            row[17] = threading.get_native_id()
            pushed += 1
            pending = row

    def notify(*args, **kw):
        result = signal(*args, **kw)
        if pending is not None:
            pending[4] = wall()
        return result

    def park():
        nonlocal wait, wait_cpu
        wait_cpu = cpu()
        wait = wall()
        return save()

    def wake(state):
        nonlocal resumed, resume_cpu, acquired, acquired_cpu
        resumed = wall()
        resume_cpu = cpu()
        if faults and popped < len(rows):
            kind = faults.get(rows[popped][0])
            if kind in ("sleep", "work"):
                delay(kind)
        result = restore(state)
        acquired = wall()
        acquired_cpu = cpu()
        return result

    def pop():
        nonlocal popped, wait, wait_cpu, resumed, resume_cpu, acquired, acquired_cpu
        stamp = wall()
        item = get()
        seq = sequence(item)
        if seq:
            row = rows[popped]
            check(seq == row[0], "wrong FIFO")
            row[7], row[8], row[9], row[10] = wait, resumed, acquired, stamp
            row[13], row[14], row[15], row[16] = (
                wait_cpu,
                resume_cpu,
                acquired_cpu,
                cpu(),
            )
            row[18] = threading.get_native_id()
            popped += 1
        wait = wait_cpu = resumed = resume_cpu = acquired = acquired_cpu = 0
        return item

    q.not_full = Release()
    q._put, q._get = push, pop
    q.not_empty.notify = notify
    q.not_empty._release_save, q.not_empty._acquire_restore = park, wake


def worker(root, output, mode):
    check(mode in ORDER, "trial mode")
    rows = [array("Q", [0]) * len(FIELDS) for _ in range(trial.COUNT)]
    original = stream.Ingress.install

    class Monitor(trial.Monitor):
        def __init__(self, storage):
            super().__init__(storage)
            self.counters = []

        def gc_event(self, phase, info):
            if phase == "start":
                self.start_cpu = cpu()
            else:
                self.counters.append(
                    [threading.get_native_id(), cpu() - self.start_cpu]
                )
            super().gc_event(phase, info)

        def finish(self):
            result = super().finish()
            result["gc_cpu"] = self.counters
            return result

    def install(self, conn, link):
        original(self, conn, link)
        d = conn._dispatcher
        start = d.start

        def launch():
            start()
            observe(d._queue, rows, FAULTS if mode == "calibrate" else {})

        d.start = launch

    with (
        patch.object(stream.Ingress, "install", install),
        patch.object(trial, "Monitor", Monitor),
    ):
        trial.worker(root, output, "plain" if mode == "calibrate" else mode)
    path = output / "record.json"
    data = json.loads(path.read_bytes())
    data["queue_clock"] = {
        "mode": mode,
        "fields": FIELDS,
        "rows": [list(row) for row in rows],
    }
    path.write_text(json.dumps(data))


if __name__ == "__main__":
    folder = Path(sys.argv[1])
    folder.mkdir()
    for mode in ORDER:
        print(mode, flush=True)
        stream.run(folder / mode, "lite", False, measure=True, storage=mode + "+clock")
