"""Offline C3 shadow only. Compare full trace bodies with a local sink.

No server, HTTP, device transport or generated commands beyond verified DISARM.
The worker process is persistent. Only fixed layout C3 bytes cross the pipe.
"""

import hashlib
import json
import struct
import subprocess
import sys
import threading
import time
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import patch

import m2_c3_stream as stream
import m2_ring_load as trial
from m2_export_probe import compact
from m2_luwu_concurrent import check
from m2_trace_ring import LAYOUTS, unpack
from m2_trace_snapshot import snapshot

COMPACT = ("idle", "bulk", "sliced", "process")
ORIGINAL = ("original_idle", "original")
MODES = COMPACT + ORIGINAL
ORDER = COMPACT + COMPACT[::-1] + ORIGINAL + ORIGINAL[::-1]
IDLE = ("idle", "original_idle")
FIRST = 2450
INTERVAL = 60
REQUESTS = 15
CHUNK = 64
CAPACITY = 6000
MAX = CAPACITY * max(x.binary.size for x in LAYOUTS)
now = time.monotonic_ns


def digest(body):
    return len(body), hashlib.sha256(body).hexdigest()


def encode(rows, chunk=None):
    if chunk is None:
        return compact(list(map(unpack, rows)))
    check(chunk > 0, "bad chunk")
    blocks = []
    for first in range(0, len(rows), chunk):
        blocks.append(compact(list(map(unpack, rows[first : first + chunk])))[1:-1])
        time.sleep(0)
    return b"[" + b",".join(blocks) + b"]"


def restore(payload):
    pos = 0
    rows = []
    while pos < len(payload):
        index = payload[pos]
        check(index < len(LAYOUTS) and len(rows) < CAPACITY, "invalid tag or count")
        end = pos + LAYOUTS[index].binary.size
        check(end <= len(payload), "short payload")
        rows.append(unpack(payload[pos:end]))
        pos = end
    check(len(rows) == CAPACITY, "incomplete trace")
    return rows


def child():
    pipe = sys.stdin.buffer
    print("ready", flush=True)
    while header := pipe.read(4):
        (size,) = struct.unpack("<I", header)
        check(0 < size <= MAX, "size")
        data = pipe.read(size)
        check(len(data) == size, "truncated body")
        print(json.dumps(digest(compact(restore(data)))), flush=True)


@contextmanager
def sink(mode):
    check(mode in MODES, "mode")
    if mode != "process":
        yield None
        return
    code = "import sys;sys.path.insert(0,sys.argv[1]);from m2_live_export import child;child()"
    with subprocess.Popen(
        [sys.executable, "-I", "-B", "-c", code, str(Path(__file__).resolve().parent)],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
    ) as p:
        try:
            check(p.stdout.readline() == b"ready\n", "process startup")
            yield p
        finally:
            p.stdin.close()
            try:
                p.wait(3)
            except subprocess.TimeoutExpired:
                p.kill()
                p.wait()
                raise
            check(p.returncode == 0, "process failure")


def consume(rows, mode, pipe):
    if mode == "original":
        return digest(compact(rows))
    if mode == "process":
        check(
            len(rows) == CAPACITY and all(type(x) is bytes for x in rows),
            "unpacked row",
        )
        body = b"".join(rows)
        pipe.stdin.write(struct.pack("<I", len(body)))
        pipe.stdin.write(body)
        pipe.stdin.flush()
        return tuple(json.loads(pipe.stdout.readline()))
    check(mode in ("bulk", "sliced"), "reader mode")
    return digest(encode(rows, None if mode == "bulk" else CHUNK))


class Reader(trial.Monitor):
    def __init__(self, mode, variant, pipe):
        super().__init__(mode)
        self.variant = variant
        self.pipe = pipe
        self.ready = threading.Event()
        self.reads = []
        self.copies = []
        self.thread = threading.Thread(
            target=self.read_trace, name="local-trace-reader", daemon=True
        )

    def take(self, seq):
        result = super().take(seq)
        if len(self.takes) == FIRST:
            self.ready.set()
        return result

    def watch(self, lease):
        super().watch(lease)
        self.thread.start()

    def read_trace(self):
        if not self.ready.wait(45):
            return
        for i in range(REQUESTS):
            # Absolute deadlines do not shift future requests after a slow body.
            due = (
                self.takes[FIRST - 1][1]
                + (i * INTERVAL + 2) * stream.NS
                + (i % 4) * 2_000_000
            )
            left = due - now()
            if left > 0:
                time.sleep(left / 1e9)
            start = now()
            cpu = time.thread_time_ns()
            if self.variant in IDLE:
                locked = end = post = start
                size, sha = 0, None
            else:
                with self.owner.lock:
                    locked = now()
                    rows = (
                        list(self.owner.trace_events)
                        if self.variant == "original"
                        else snapshot(self.owner.trace_events)
                    )
                    end = now()
                post = now()
                check(len(rows) == CAPACITY, "ring not full")
                size, sha = consume(rows, self.variant, self.pipe)
                # Keep only immutable references. Check the exact snapshot after timing.
                self.copies.append(rows)
            self.reads.append(
                [
                    due,
                    start,
                    locked,
                    end,
                    post,
                    now(),
                    time.thread_time_ns() - cpu,
                    size,
                    sha,
                ]
            )

    def finish(self):
        self.thread.join(2)
        check(
            not self.thread.is_alive() and len(self.reads) == REQUESTS,
            "incomplete reader",
        )
        result = super().finish()
        check(self.reads[-1][5] < self.takes[-1][1], "read overran capture")
        if self.variant not in IDLE:
            for row, copy in zip(self.reads, self.copies, strict=True):
                check(digest(encode(copy)) == tuple(row[-2:]), "different JSON")
        result["export"] = {
            "mode": self.variant,
            "tid": self.thread.native_id,
            "reads": self.reads,
        }
        return result


def worker(root, output, mode):
    with (
        sink(mode) as pipe,
        patch.object(trial, "Monitor", lambda m: Reader(m, mode, pipe)),
    ):
        trial.worker(root, output, "plain" if mode in ORIGINAL else "packed")


if __name__ == "__main__":
    folder = Path(sys.argv[1])
    baseline_only = sys.argv[2:] == ["--baseline"]
    check(baseline_only or not sys.argv[2:], "args")
    folder.mkdir(exist_ok=baseline_only)
    for i, mode in enumerate(ORDER):
        if baseline_only and mode not in ORIGINAL:
            continue
        check(not (folder / f"{i}-{mode}").exists(), "existing trial")
        print(i, mode, flush=True)
        stream.run(
            folder / f"{i}-{mode}",
            "lite",
            False,
            measure=True,
            storage=mode + "+export",
        )
