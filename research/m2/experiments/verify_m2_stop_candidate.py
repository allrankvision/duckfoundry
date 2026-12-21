"""Reproduce two rt02 shutdown races using the real controller and a memory sink."""

import argparse
import gc
import json
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from pathlib import Path
from threading import Event, Thread
from types import SimpleNamespace

if __package__:
    from . import m2_shadow_load as shadow
    from .m2_host_timing import require
else:
    import m2_shadow_load as shadow
    from m2_host_timing import require


def trial(lib, candidate, boundary):
    import wire  # Resolved by the hash-bound runtime, never an installed bridge.

    frames = []
    entered, resume = Event(), Event()

    class Sink:
        def notify(self, name, payload):
            command = wire.COMMAND.unpack(payload)
            require(name == "duck_command" and command[4] == 0, "expected DISARM")
            frames.append(command[1:3])

    def pause(fn):
        def wait(*args):
            entered.set()
            require(resume.wait(5), "resume timeout")
            return fn(*args)

        return wait

    with ExitStack() as local:
        c = lib.posture.PostureController(Sink(), data_dir=lib.folder)
        c.attach_forward_avoidance(lib.guard(None))
        c.servo_feedback_log = lib.servo(lib.folder / "servo.log")
        local.callback(c.servo_feedback_log.close)
        tape = lib.tape()
        tape.attach(c)
        local.callback(gc.callbacks.remove, tape.collection_event)
        c.mode = "shadow"
        timer = lib.timer(c)
        c._m2_idle_clock = timer
        sample = 30_000_000
        c.receive(
            wire.STATE.pack(b"DQS2", 2, 225, 32767, 3000, sample, sample, *([0] * 58))
            + wire.KNEE_LOAD.pack(0xF000, 0, 0)
        )
        with ThreadPoolExecutor(2) as pool:
            try:
                if boundary == "worker":
                    timer.dispatch(time.monotonic_ns())
                    require(frames == [(1, sample)], "missing initial pulse")
                    c.step = pause(c.step)
                    worker = pool.submit(c.run)
                    require(entered.wait(5), "worker timeout")
                    c.stop()
                    require(frames[-1] == (2, 0), "missing terminal")
                    expected = [(1, sample), (2, 0)] + (
                        [] if candidate else [(3, sample)]
                    )
                else:
                    # Dispatch holds the controller lock after ready() succeeds.
                    c._send_motion_locked = pause(c._send_motion_locked)
                    worker = pool.submit(timer.dispatch, time.monotonic_ns())
                    require(entered.wait(5), "dispatch timeout")
                    closer = pool.submit(c.stop)
                    require(c.stop_event.wait(5), "stop timeout")
                    expected = [(1, 0)] if candidate else [(1, sample), (2, 0)]
                resume.set()
                worker.result(5)
                if boundary == "dispatch":
                    closer.result(5)
                if candidate:
                    c.stop()
                require(frames == expected and c.seq == frames[-1][0], str(frames))
                require(
                    not (timer.error or c.last_error or tape.error), "unexpected error"
                )
            finally:
                c.stop_event.set()
                resume.set()
        return {"candidate": candidate, "boundary": boundary, "commands": frames}


def services(lib, failure):
    """Start only the derived policy, DISARM clock and log against a memory sink."""
    import wire
    from m2_stop_lifecycle import run

    calls = []
    pulse = Event()
    sample = 30_000_000

    def mark(label):
        calls.append(label)
        if label == failure:
            raise OSError(label)

    class Sink:
        def disconnect(self):
            mark("disconnect")

        def notify(self, name, payload):
            command = wire.COMMAND.unpack(payload)
            require(
                name == "duck_command" and command[4] == 0, "unexpected notification"
            )
            require(command[2] in (0, sample), "unknown sample")
            mark("pulse" if command[2] else "terminal")
            if command[2]:
                pulse.set()

    def stub(name):
        return SimpleNamespace(
            start=lambda: mark(name + ".start"), close=lambda: mark(name + ".close")
        )

    c = lib.posture.PostureController(Sink(), data_dir=lib.folder)
    c.attach_forward_avoidance(lib.guard(None))
    log = c.servo_feedback_log = lib.servo(lib.folder / "feedback.log")
    tape = lib.tape()
    tape.attach(c)
    timer = lib.timer(c)
    c.mode = "shadow"
    worker = Thread(target=c.run, daemon=True)
    recovery = stub("recovery")
    recovery.stop = Event()

    def app():
        c.receive(
            wire.STATE.pack(b"DQS2", 2, 225, 32767, 3000, sample, sample, *([0] * 58))
            + wire.KNEE_LOAD.pack(0xF000, 0, 0)
        )
        require(pulse.wait(3), "no clock pulse")
        mark("app")

    try:
        run(
            c,
            timer,
            worker,
            c.bridge,
            recovery,
            stub("avoidance"),
            stub("tof"),
            stub("ipc"),
            stub("mouth"),
            stub("access"),
            stub("voice"),
            SimpleNamespace(run=app),
        )
    except OSError as exc:
        require(failure and str(exc) == failure, "different exception")
    else:
        require(not failure, "missing failure")
    finally:
        gc.callbacks.remove(tape.collection_event)
    require(
        c.stop_event.is_set() and c.mode == "off" and recovery.stop.is_set(),
        "still active",
    )
    require(not (timer.error or tape.error or c.last_error), "controller error")
    require(
        not any(t.is_alive() for t in (timer.thread, log.writer, worker)),
        "unjoined thread",
    )
    require(
        calls.count("terminal") == 1 and calls[-1] == "disconnect", "bad terminal count"
    )
    terminal = calls.index("terminal")
    require(
        "pulse" not in calls[terminal:]
        and not any(k.endswith(".close") for k in calls[:terminal]),
        "terminal order",
    )
    require(c._m2_fence.failed == (failure == "terminal"), "hidden terminal failure")
    require(log.drain.drained.is_set() and log.file.emit_failures == 0, "log failure")
    return {"failure": failure, "calls": calls}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--candidate", action="store_true")
    group.add_argument("--lifecycle", action="store_true")
    args = parser.parse_args()
    with ExitStack() as stack:
        lib = shadow.runtime(
            stack, args.archive, stop_fence=args.candidate, lifecycle=args.lifecycle
        )
        for name in ("worker", "dispatch"):
            print(json.dumps(trial(lib, args.candidate or args.lifecycle, name)))
        if args.lifecycle:
            for failure in (
                None,
                "app",
                "voice.start",
                "recovery.close",
                "terminal",
                "disconnect",
            ):
                print(json.dumps(services(lib, failure)))
