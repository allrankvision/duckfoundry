"""Pinned rt02 owner, synthetic 100 Hz source and memory-only DISARM sink."""

import gc
import json
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack, nullcontext
from itertools import islice, pairwise
from pathlib import Path
from threading import Event
from types import SimpleNamespace as NS
from unittest.mock import patch

import m2_shadow_load as shadow
from m2_export_probe import compact
from m2_export_ring import DeferredTail, observe, retain_anchor
from m2_host_timing import Trace, require


def compete(controller, deadline, load):
    """One competing thread. Measure actual overlap rather than assume it."""
    ns = time.monotonic_ns
    time.sleep(max(0, deadline - ns()) / 1e9)
    request = ns()
    with controller.lock if load == "locked" else nullcontext():
        begin = ns()
        cpu = time.thread_time_ns()
        if load != "base":
            while time.thread_time_ns() - cpu < 30_000_000:
                sum(range(100))
                if ns() - begin > 2_000_000_000:
                    raise TimeoutError("load timeout")
        spent = time.thread_time_ns() - cpu
        end = ns()
    return {
        "deadline": deadline,
        "request": request,
        "begin": begin,
        "end": end,
        "cpu": spent,
    }


def run(lib, stack, *, deferred=False, coverage=False):
    import wire

    sends = []
    arrival = []
    ns = time.monotonic_ns
    sensors = list(shadow.SENSORS.iter_unpack(shadow.sample_block()))

    class Sink:
        def notify(self, name, payload):
            cmd = wire.COMMAND.unpack(payload)
            require(name == "duck_command" and cmd[4] == 0, "unexpected command")
            sends.append((ns(), cmd[1], cmd[2]))

    c = lib.posture.PostureController(Sink(), data_dir=lib.folder)
    c.attach_forward_avoidance(lib.guard(None))
    c.servo_feedback_log = lib.servo(lib.folder / "local.log")
    stack.callback(c.servo_feedback_log.close)
    routes = {}
    ui = NS(expose_api=lambda method, path, fn: routes.update({path: fn}))
    with patch.dict(sys.modules, {"fastapi.responses": NS(Response=object)}):
        timer = lib.register(ui, NS(controller=c), None)
    stack.callback(gc.callbacks.remove, timer.tape.collection_event)
    lib.register.__globals__.update(
        islice=islice,
        JSONResponse=lambda content: compact(content),
        HTTPException=ValueError,
    )
    tail = routes["/api/posture/v1/passive-tail"]
    c.mode = "shadow"

    def frame(seq):
        sample = seq * 10000
        sensor = sensors[seq % len(sensors)]
        c.receive(
            wire.STATE.pack(
                b"DQS2",
                2,
                225,
                32767,
                seq,
                sample,
                sample,
                c.seq,
                0,
                10000,
                0,
                0,
                0,
                0,
                *sensor,
                *([0] * 15),
                *sensor[6:],
            )
            + wire.KNEE_LOAD.pack(0xF000, 0, 0)
        )

    for seq in range(1700, 3000):
        frame(seq)
    c._m2_trace = Trace(c.lock, capacity=16384)
    running = Event()

    def source():
        start = ns()
        for i in range(4000):
            if c.stop_event.wait(max(0, (start + i * 10000000 - ns()) / 1e9)):
                return
            frame(3000 + i)
            arrival.append(ns())
            running.set()
        raise RuntimeError("timeout")

    timer.start()

    def measure(which):
        missed = c.loop_missed
        skipped = timer.skipped
        times = []

        def export():
            lib.register.__globals__["JSONResponse"] = (
                (lambda content: retain_anchor(content, compact))
                if which == "anchor"
                else lambda content: compact(content)
            )
            if which in ("late", "sliced"):
                lib.register.__globals__["JSONResponse"] = lambda content: DeferredTail(
                    content, chunked=which == "sliced"
                )
            times.append(ns())
            result = tail()
            times.append(ns())
            return result

        split = []

        def wait():
            if deferred:
                time.sleep(max(0, (times[0] + 275000000 - ns()) / 1e9))
            else:
                time.sleep(0.25)
            split.append((c.loop_missed, timer.skipped))
            times.append(ns())

        time.sleep(0.05)
        if which == "quiet":
            times.extend([ns()] * 2)
            time.sleep(0.025)
            wait()
            size = 0
        elif which == "plain":
            export()
            wait()
            size = 0
        else:
            body, report = observe(c, export, wait)
            size = len(compact(report))
        done = ns()
        time.sleep(max(0.01, (times[0] + 455000000 - ns()) / 1e9) if deferred else 0.12)
        start, end, stamp = times

        def gap(rows, boundary):
            return max(
                b - a
                for a, b in pairwise(rows)
                if a < boundary + 100000000 and b >= boundary
            )

        tx = [v[0] for v in sends]
        require(
            not c.stop_event.is_set()
            and not timer.error
            and timer.steps
            and timer.sends,
            "inactive loop",
        )
        return {
            "case": which,
            "export_ns": end - start,
            "post_ns": done - stamp,
            "export_rx_ns": gap(arrival, start),
            "post_rx_ns": gap(arrival, stamp),
            "export_send_ns": gap(tx, start),
            "post_send_ns": gap(tx, stamp),
            "post_skipped": timer.skipped - split[0][1],
            "post_missed": c.loop_missed - split[0][0],
            "skipped": timer.skipped - skipped,
            "missed": c.loop_missed - missed,
            "bytes": size,
            "body_bytes": len(body) if size else 0,
            "encode_ns": report["completed_ns"] - report["encode_start_ns"]
            if which in ("late", "sliced")
            else 0,
            "rows": len(report["frames"]) if size else 0,
        }

    def stress(which, load):
        time.sleep(0.04)
        start = ns()
        with c.lock:
            skipped = timer.skipped
            offset = len(sends) - 1
            missed = c.loop_missed
            late = len(timer.late_starts)
        job = pool.submit(compete, c, start + 280_000_000, load)

        def until(t):
            require(
                not c.stop_event.wait(max(0, (start + t - ns()) / 1e9)), "cancelled"
            )

        def recover():
            until(275_000_000)

        def after():
            until(410_000_000)

        if which == "quiet":
            after()
            report = None
        else:
            lib.register.__globals__["JSONResponse"] = lambda content: DeferredTail(
                content, chunked=which == "sliced"
            )
            _, report = observe(c, tail, recover, after_encode=after)
            compact(report)
        marker = job.result(2)
        until(455_000_000)
        with c.lock:
            packets = sends[offset:]
            omitted = timer.skipped - skipped
            lost = c.loop_missed - missed
            delays = timer.late_starts[late:]
        jumps = [
            (a[2] // 10000, b[2] // 10000, b[2] // 20000 - a[2] // 20000 - 1)
            for a, b in pairwise(packets)
            if b[2] // 20000 > a[2] // 20000 + 1
        ]
        require(sum(r[2] for r in jumps) == omitted, "dispatch accounting")
        require(sum(r[1] for r in delays) == lost, "late accounting")
        require(not timer.error and not c.stop_event.is_set(), "worker error")
        return {
            "case": which,
            "load": load,
            "start": start,
            "marker": marker,
            "record": report,
            "skipped": omitted,
            "missed": lost,
            "jumps": jumps,
            "delays": delays,
            "packets": packets,
        }

    verified = []

    def verify_content():
        # Separate from timed comparisons. Capture a reference before recovery
        # and require byte equality after new feedback and policy updates.
        expected = []

        def reference(content):
            expected.append(compact(content))
            return DeferredTail(content, chunked=True)

        lib.register.__globals__["JSONResponse"] = reference
        body, report = observe(c, tail, lambda: time.sleep(0.275))
        require(
            expected == [body] and len(report["frames"]) > 1,
            "deferred contents changed",
        )
        verified.append(len(body))

    with ThreadPoolExecutor(3 if coverage else 2) as pool:
        rx = pool.submit(source)
        worker = pool.submit(c.run)
        try:
            require(running.wait(1), "no source")
            time.sleep(0.25)
            cases = (
                ("quiet", "anchor", "late", "sliced")
                if deferred
                else ("quiet", "plain", "parse", "anchor")
            )
            if coverage:
                for order in (("base", "cpu", "locked"), ("locked", "cpu", "base")):
                    for load in order:
                        modes = ("quiet", "late", "sliced")
                        for which in modes + modes[::-1]:
                            print(json.dumps(stress(which, load)), flush=True)
            else:
                for which in (cases + cases[::-1]) * 3:
                    print(json.dumps(measure(which)), flush=True)

            if deferred:
                for _ in range(3):
                    verify_content()

            def interrupt():
                time.sleep(0.05)
                other = ThreadPoolExecutor(1)
                try:
                    nested = other.submit(observe, c, tail, lambda: None)
                    require(
                        str(nested.exception(1)) == "observation busy", "nested read"
                    )
                finally:
                    other.shutdown()
                c.stop()

            try:
                if deferred:
                    lib.register.__globals__["JSONResponse"] = lambda content: (
                        DeferredTail(content, chunked=True)
                    )
                observe(c, tail, interrupt)
            except ValueError as exc:
                require(
                    str(exc) == "inactive observation" and not c._m2_observing,
                    "stop handling",
                )
            else:
                raise RuntimeError("published after stop")
        finally:
            c.stop()
            timer.thread.join(2)
            rx.result(2)
            worker.result(2)
    require(
        not timer.error
        and not timer.tape.error
        and not c.last_error
        and not timer.thread.is_alive(),
        "controller failure",
    )
    require(
        timer.steps
        and timer.sends
        and sends[-1][-1] == 0
        and sum(s[2] == 0 for s in sends) == 1,
        "dispatch failure",
    )
    print(
        json.dumps(
            {
                "sends": timer.sends,
                "steps": timer.steps,
                "terminal": sends[-1][1:],
                "verified_sizes": verified,
                "received": len(arrival),
            }
        )
    )


if __name__ == "__main__":
    with ExitStack() as stack:
        run(
            shadow.runtime(stack, Path(sys.argv[1]), owner=True),
            stack,
            deferred=sys.argv[2:] in (["--defer"], ["--coverage"]),
            coverage=sys.argv[2:] == ["--coverage"],
        )
