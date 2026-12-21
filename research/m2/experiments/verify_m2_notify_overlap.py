"""Run pinned stock shadow step/receive methods against a memory-only sink."""

import json
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from pathlib import Path
from types import MethodType

import m2_shadow_load as shadow
from m2_export_probe import ROOT, pinned
from m2_host_timing import method, require
from m2_stock_compact import ROW, Journal, instrument

clock = time.monotonic_ns


def run(lib, stack, *, compact=False, capture=False):
    import wire

    source = pinned(
        ROOT / "m2-controller-20261218-link-charged/stock-src/controller.py",
        "d412940009de981a543f94773f2d39b338ea5a78224ee0a1179361ed0e7fc6a2",
    ).decode()
    state = {}

    class Sink:
        def notify(self, name, packet):
            cmd = wire.COMMAND.unpack(packet)
            require(
                name == "duck_command" and cmd[4] == 0 and c.lock._is_owned(),
                "expected locked disarm",
            )
            state.update(begin=clock(), command=cmd[1], source=cmd[2])
            if state["case"] == "inside":
                rendezvous()
            state["end"] = clock()

    c = lib.posture.PostureController(Sink(), data_dir=lib.folder)
    c.attach_forward_avoidance(lib.guard(None))
    c.servo_feedback_log = lib.servo(lib.folder / "stock.log")
    stack.callback(c.servo_feedback_log.close)
    c.mode = "shadow"
    scope = vars(lib.controller).copy()
    for key in ("step", "_send_motion_locked", "receive"):
        text = method(source, "Controller", key)
        if key == "receive":
            text = text.replace(
                "with self.lock:\n            old = self.feedback",
                "mark_attempt()\n        with self.lock:\n            state['acquired']=clock()\n            old = self.feedback",
            )
        exec(compile(text, "<stock " + key + ">", "exec"), scope)  # noqa: S102 - pinned methods only
        setattr(c, key, MethodType(scope[key], c))
    if compact:
        plain = c._send_motion_locked
        journal = Journal(8192)
        scope["journal"] = journal
        body = instrument(method(source, "Controller", "_send_motion_locked"))
        exec(compile(body, "<compact shadow>", "exec"), scope)  # noqa: S102 - pinned method
        measured = MethodType(scope["_send_motion_locked"], c)
        c._send_motion_locked = measured
    sensors = list(shadow.SENSORS.iter_unpack(shadow.sample_block()))

    def frame(seq):
        vals = sensors[seq % len(sensors)]
        c.receive(
            wire.STATE.pack(
                b"DQS2",
                2,
                225,
                32767,
                seq,
                seq * 10000,
                seq * 10000,
                c.seq,
                0,
                10000,
                0,
                0,
                0,
                0,
                *vals,
                *([0] * 15),
                *vals[6:],
            )
            + wire.KNEE_LOAD.pack(0xF000, 0, 0)
        )

    def attempt():
        state["attempt"] = clock()
        waiting.set()

    scope.update(mark_attempt=attempt, state=state, clock=clock)
    waiting = threading.Event()
    for seq in range(2900, 3000):
        frame(seq)

    if capture:
        require(compact, "compact journal required")
        packets = []
        state["case"] = "capture"

        def collect(name, packet):
            Sink.notify(c.bridge, name, packet)
            packets.append(packet)

        c.bridge.notify = collect
        for i in range(64):
            frame(3000 + i)
            if i % 2 == 0:
                c.step()
        calls = journal.records()
        require(len(calls) == len(packets) == 32, "missing shadow call")
        for i, (row, packet) in enumerate(zip(calls, packets, strict=True)):
            cmd = wire.COMMAND.unpack(packet)
            require(
                row[:3] == (cmd[1], 3000 + 2 * i, cmd[2])
                and cmd[2] == (3000 + 2 * i) * 10000
                and row[-1],
                "packet mismatch",
            )
        return calls, packets

    def rendezvous():
        state["pause"] = clock()
        start.set()
        require(waiting.wait(2), "receiver did not enter")
        time.sleep(0.09)
        state["resume"] = clock()

    def other(seq):
        require(start.wait(2), "sender did not enter")
        frame(seq)

    with ThreadPoolExecutor(1) as pool:
        for i, case in enumerate(("inside", "outside", "outside", "inside") * 2):
            state.clear()
            state["case"] = case
            start = threading.Event()
            waiting.clear()
            worker = pool.submit(other, 3000 + i)
            c.step()
            if case == "outside":
                require(not c.lock._is_owned(), "lock still held")
                rendezvous()
            worker.result(2)
            r = next(r for r in reversed(c.trace_events) if r["kind"] == "feedback")
            require(
                r["seq"] == 3000 + i and state["source"] == (2999 + i) * 10000,
                "wrong frame",
            )
            state.update(seq=r["seq"], rx=r["rx_ns"], record=r["ns"])
            require(
                state["rx"] <= state["attempt"] <= state["acquired"] <= state["record"],
                "clock order",
            )
            if case == "inside":
                require(
                    state["attempt"] < state["end"] <= state["acquired"],
                    "missed blocking",
                )
            else:
                require(
                    state["end"] <= state["attempt"]
                    and state["record"] < state["resume"],
                    "missed control",
                )
            if compact:
                cmd, src, sample, t0, t1, t2, ok = journal.records()[-1]
                require(
                    ok
                    and (cmd, src, sample)
                    == (state["command"], 2999 + i, state["source"])
                    and t0 <= t1 <= state["begin"] <= state["end"] <= t2,
                    "wrong bracket",
                )
                state.update(encode_ns=t1 - t0, notify_ns=t2 - t1)
            print(json.dumps(state), flush=True)
    if compact:
        # Alternate order to balance warmup and drift. Identical targets and
        # sources, consecutive command numbers. No sleeps in either path.
        state["case"] = "benchmark"
        samples = {"plain": [], "compact": []}
        packets = []

        def sink(name, packet):
            require(name == "duck_command" and c.lock._is_owned(), "lock")
            packets.append(packet)

        c.bridge.notify = sink
        with c.lock:
            fb = c.feedback
            initial = c.seq
            for block in range(24):
                for key in (
                    ("plain", "compact") if block % 2 == 0 else ("compact", "plain")
                ):
                    fn = plain if key == "plain" else measured
                    for _ in range(256):
                        start = clock()
                        fn(fb, 0, fb.targets)
                        elapsed = clock() - start
                        if block >= 4:
                            samples[key].append(elapsed)
        for i, packet in enumerate(packets, 1):
            require(
                packet
                == wire.encode_command(
                    (initial + i) & 0xFFFFFFFF, fb.sample_us, 0, fb.targets
                ),
                "payload changed",
            )
        rows = journal.records()[8:]
        require(
            len(rows) == 6144
            and all(
                ok and src == fb.seq and us == fb.sample_us and a <= b <= d
                for _, src, us, a, b, d, ok in rows
            ),
            "compact records",
        )
        packets.clear()
        # Include inference, the normal trace ring and lock traffic in step.
        samples.update(plain_step=[], compact_step=[])
        for i in range(1200):
            frame(3008 + i)
            key = "plain_step" if i % 4 in (0, 3) else "compact_step"
            c._send_motion_locked = plain if key == "plain_step" else measured
            start = clock()
            c.step()
            elapsed = clock() - start
            if i >= 200:
                samples[key].append(elapsed)
        calls = journal.records()[6152:]
        require(len(calls) == 600 and len(packets) == 1200, "step count")
        for i, packet in enumerate(packets):
            cmd = wire.COMMAND.unpack(packet)
            require(cmd[2] == (3008 + i) * 10000 and cmd[4] == 0, "step source")
            if i % 4 in (1, 2):
                record = calls[i // 2]
                require(
                    record[:3] == (cmd[1], 3008 + i, cmd[2]) and record[-1],
                    "step journal",
                )

        def stats(values):
            v = sorted(values)
            return [len(v), v[len(v) // 2], v[len(v) * 99 // 100], v[-1]]

        print(
            json.dumps(
                {
                    "row_bytes": ROW.size,
                    "verified_sends": 12288,
                    "step_packets": len(packets),
                    "count_median_p99_max_ns": {
                        k: stats(v) for k, v in samples.items()
                    },
                }
            )
        )


if __name__ == "__main__":
    with ExitStack() as stack:
        run(
            shadow.runtime(stack, Path(sys.argv[1])),
            stack,
            compact=sys.argv[2:] == ["--compact"],
        )
