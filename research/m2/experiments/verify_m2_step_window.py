"""Paired CPU cost and paced synthetic feedback. No hardware or endpoints."""

import argparse
import json
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from itertools import pairwise
from threading import Event

from m2_host_timing import PINS, change, method, require
from m2_step_window import Window
from verify_m2_source_freeze import RT, load, original

NS = time.monotonic_ns
PERIOD = 10_000_000
FIRST = 3000


class Sink:
    def __init__(self):
        self.frames = []
        self.delay = False
        self.holds = []

    def notify(self, name, packet):
        if self.delay and len(self.frames) in (10, 30, 50, 70):
            start = NS()
            time.sleep(0.024)
            self.holds.append((len(self.frames), start, NS()))
        stamp = NS()
        _, cmd, us, *_ = load.COMMAND.unpack(packet)
        self.frames.append((cmd, us // 10000, us, stamp, packet))


def frame(seq):
    import wire

    sample = seq * 10000
    return wire.STATE.pack(
        b"DQS2", 2, 225, 32767, seq, sample, sample, *([0] * 58)
    ) + wire.KNEE_LOAD.pack(0, 0, 0)


def setup(lib, window):
    sink = Sink()
    out = load.DisarmOnly(sink)
    c = out.owner = lib.posture.PostureController(out, data_dir=lib.folder)
    c.attach_forward_avoidance(lib.guard(None))
    clock = lib.timer(c)
    c._m2_idle_clock = clock
    plain = original("19-p0-watch", lib, independent=True)
    timed = window.wrap_step(original("19-p0-watch", lib, window, independent=True))
    for i in range(FIRST - 20, FIRST):
        c.receive(frame(i))
        plain(c)
    del c._m2_idle_clock
    require(not sink.frames and c.mode == "shadow", "unexpected warmup")
    # Do not carry the last warm-up event into the measurement.
    return c, lib.timer(c), sink, plain, timed


def cpu(lib):
    # One instance, counterbalanced order, same input for each pair.
    n = 2000
    window = Window(n)
    c, clock, sink, plain, timed = setup(lib, window)
    c._m2_idle_clock = clock
    rows = []
    for i in range(n):
        c.receive(frame(FIRST + i))
        durations = []
        for step in (timed, plain) if i % 2 else (plain, timed):
            start = time.thread_time_ns()
            step(c)
            durations.append(time.thread_time_ns() - start)
        rows.append(durations[::-1] if i % 2 else durations)
    require(
        not sink.frames and not window.invalid and len(window.steps.export()) == n,
        "CPU trace",
    )
    return rows


def return_gate(clock):
    """Only alter the pinned offline clock. Still check freshness on every wake."""
    raw = load.checked((RT / "host/posture_cockpit.py").read_bytes(), PINS["rt02"][1])
    code = change(
        method(raw.decode(), "IdleClock", "dispatch"),
        "self.next_ns=now+14_000_000",
        "self.next_ns=end+14_000_000",
    )
    scope = {"time": time}
    exec(code, scope)  # noqa: S102 - digest-pinned isolated dispatch only
    clock.dispatch = scope["dispatch"].__get__(clock)


def paced(lib, enabled, *, stall, n=80, after=False, delay=False):
    window = Window(n)
    c, clock, sink, plain, timed = setup(lib, window)
    if after:
        return_gate(clock)
    sink.delay = delay
    step = timed if enabled else plain
    if enabled:
        c._send_motion_locked = window.wrap_send(c, c._send_motion_locked)
        clock.dispatch = window.wrap_dispatch(clock.dispatch)
    pauses = []
    if stall:
        policy = c.policy._policy
        original_infer = policy.infer

        def delayed(*args, **kwargs):
            action = original_infer(*args, **kwargs)
            if current[0] in (10, 30, 50, 70):
                start = NS()
                time.sleep(0.036)
                pauses.append((current[0], start, NS()))
            return action

        policy.infer = delayed
    current = [0]
    frames = [frame(FIRST + i) for i in range(2 * n)]
    wait = Event()

    def until(target):
        remaining = target - NS()
        if remaining > 0:
            wait.wait(remaining / 1e9)

    def compute():
        durations = []
        for i in range(n):
            due = origin + (2 * i + 1) * PERIOD + PERIOD // 2
            until(due)
            if NS() >= due + 2 * PERIOD:
                continue  # skip missed computation slots, never send a burst
            current[0] = i
            start = NS()
            step(c)
            durations.append((i, start, NS()))
        return durations

    clock.start()
    try:
        with ThreadPoolExecutor(1) as pool:
            origin = NS() + 20_000_000
            work = pool.submit(compute)
            rx = []
            for i, data in enumerate(frames):
                until(origin + i * PERIOD)
                start = NS()
                c.receive(data)
                rx.append((start, NS()))
            durations = work.result()
            until(origin + (2 * n + 1) * PERIOD)
    finally:
        c.stop_event.set()
        clock.event.set()
        clock.thread.join(2)
    require(
        not clock.thread.is_alive() and not clock.error and bool(sink.frames),
        "worker failure",
    )
    packets = sink.frames
    require(
        clock.sends == len(packets) and clock.steps == len(durations),
        "out-of-window or missing rows",
    )
    trace = window.export(len(durations), packets) if enabled else None
    slots = [p[1] // 2 for p in packets]
    require(
        all(FIRST // 2 <= slot < FIRST // 2 + n for slot in slots)
        and slots == sorted(set(slots))
        and slots[-1] - slots[0] + 1 - len(slots) == clock.skipped,
        "slot accounting",
    )
    if after:
        require(
            trace
            and all(b[4] - a[5] >= 14_000_000 for a, b in pairwise(trace["sends"])),
            "short return gap",
        )
    return {
        "enabled": enabled,
        "after": after,
        "holds": sink.holds,
        "origin": origin,
        "rx": rx,
        "durations": durations,
        "pauses": pauses,
        "trace": trace,
        "packets": [[*p[:4], p[4].hex()] for p in packets],
        "skipped": clock.skipped,
        "obsolete": clock.obsolete,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--stall", action="store_true")
    parser.add_argument(
        "--spacing",
        action="store_true",
        help="compare decision/return gating with delayed synthetic notify",
    )
    args = parser.parse_args()
    with ExitStack() as stack:
        lib = load.runtime(stack, RT)
        print(
            json.dumps(
                {
                    "cpu": cpu(lib),
                    "trials": [
                        paced(
                            lib,
                            args.spacing or bool(flag),
                            stall=args.stall,
                            after=args.spacing and bool(flag),
                            delay=args.spacing,
                        )
                        for flag in (0, 1, 1, 0, 1, 0, 0, 1)
                    ],
                }
            )
        )
