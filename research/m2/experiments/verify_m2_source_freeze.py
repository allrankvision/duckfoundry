"""CPU-only ordering replay. No endpoints, real-time claims or device actions.

Use pinned step methods, synthetic DQS2 measurements and historical sample IDs.
A parked inference creates a deterministic opportunity for incoming frames.
No socket or hardware bridge exists. Each case starts with an unused idle slot.
"""
import json
import tarfile
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from threading import Event, local
from unittest.mock import patch

import m2_shadow_load as load
from m2_dispatch_window import ROOT, Timeline, require
from m2_historical_lineage import analyze
from m2_stock_slot import PINS

RT = ROOT / "m2-controller-20261219-p0-rt02/probe01"


def original(name, lib, timing=None, *, independent=False):
    path = ROOT / ("m2-controller-202612" + name) / "probe01/release.tar.gz"
    with tarfile.open(path) as bundle:
        raw = load.checked(bundle.extractfile("./python/controller.py").read(),
                           PINS["python/controller.py"])
    if independent:
        raw = load.checked((RT / "host/controller.py").read_bytes(), load.host.PINS["rt02"][0])
    scope = vars(lib.controller).copy()
    text = load.host.method(raw.decode(), "Controller", "step")
    if timing is not None:
        from m2_step_timing import instrument
        scope["_mark"] = timing.mark
        text = instrument(text)
    exec(text, scope)
    return scope["step"]


class Recorder:
    def __init__(self):
        self.samples = []
        self.packets = []

    def notify(self, name, packet):
        magic, _, sample, mode, *rest = load.COMMAND.unpack(packet)
        require(name == "duck_command" and magic == b"DQC1" and mode == 0,
                "only simulated DISARM")
        self.samples.append(sample)
        self.packets.append(bytes(packet))


def replay(lib, stock, timeline, number, *, independent, interrupt=None, timing=None, packets=None):
    import wire

    cmd = timeline.tx[number]
    first = cmd[1]
    latest = timeline.latest(number)
    require(first <= latest and timeline.rx[latest + 1][17] > cmd[5],
            "ambiguous lock order")
    sink = Recorder()
    outlet = load.DisarmOnly(sink) if independent else sink
    c = lib.posture.PostureController(outlet, data_dir=lib.folder)
    c.attach_forward_avoidance(lib.guard(None))
    if independent:
        outlet.owner = c
        clock = c._m2_idle_clock = lib.timer(c)

    def receive(seq):
        frame = timeline.rx[seq]
        require(frame[7:9] == (225, 32767) and not frame[15], "invalid input")
        sample = frame[1]
        c.receive(wire.STATE.pack(b"DQS2", 2, 225, 32767, seq, sample, sample,
                                  *([0] * 58)) + wire.KNEE_LOAD.pack(0, 0, 0))
        require(c.feedback.seq == seq and not c.feedback.enabled, "receive")

    # Synthetic sensor warm-up, then freeze the original source in step.
    for seq in range(first - 12, first + 1):
        receive(seq)
    policy = c.policy._policy
    infer = policy.infer
    parked, resume = Event(), Event()

    def pause(*args, **kwargs):
        result = infer(*args, **kwargs)
        parked.set()
        require(resume.wait(5), "resume timeout")
        return result

    # For decode/lock races, park the next callback immediately after
    # decode_state, before the receive method takes the controller lock.
    race = timeline.rx[latest + 1][16] < cmd[5] and interrupt is None
    decoded, publish = Event(), Event()
    thread = local()

    class LocalClock:
        monotonic_ns = staticmethod(time.monotonic_ns)

        @staticmethod
        def monotonic():
            now = time.monotonic()
            if getattr(thread, "pending", False):
                thread.pending = False
                decoded.set()
                require(publish.wait(5), "receive timeout")
            return now

    decode = lib.controller.decode_state

    def mark_decoded(raw):
        fb = decode(raw)
        if race and fb.seq == latest + 1:
            thread.pending = True
        return fb

    step = lib.controller.Controller.step if independent and timing is None else stock
    if timing is not None:
        require(interrupt is None, "timing requires a complete step")
        c._send_motion_locked = timing.sender(c._send_motion_locked)

    def worker():
        step(c)
        if timing is not None:
            timing.mark("finish")

    with (patch.object(policy, "infer", pause),
          patch.object(lib.controller, "time", LocalClock),
          patch.object(lib.controller, "decode_state", mark_decoded),
          ThreadPoolExecutor(2) as pool):
        task = pool.submit(worker)
        pending = None
        try:
            require(parked.wait(5), "no inference")
            for seq in range(first + 1, latest + 1):
                receive(seq)
            if race:
                pending = pool.submit(receive, latest + 1)
                require(decoded.wait(5) and c.feedback.seq == latest, "decode race")
            require(not sink.samples, "early command")
            if interrupt == "generation":
                with c.lock:
                    c.generation += 1
            if independent:
                if interrupt == "stop":
                    c.stop_event.set()
                if interrupt == "stale":
                    c.rx_time = time.monotonic() - .080
                clock.dispatch(time.monotonic_ns())
                clock.dispatch(time.monotonic_ns())
                require(len(sink.samples) == int(interrupt is None), "idle dispatch")
            if timing is None:
                resume.set()
            else:
                timing.release(c, resume)
            task.result(timeout=5)
        finally:
            publish.set()
            resume.set()
        if pending is not None:
            pending.result(timeout=5)
            require(c.feedback.seq == latest + 1, "next feedback missing")
    chosen = latest if independent else first
    expected = [] if interrupt else [timeline.rx[chosen][1]]
    require(sink.samples == expected, "wrong source or duplicate after resume")
    if packets is not None:
        packets.extend(sink.packets)
    if timing is not None:
        return timing.report(first, chosen, expected[0], independent)
    return None if interrupt else chosen


def run(lib, name):
    t = Timeline(name)
    events = analyze(t.rows, list(t.tx.values()), t.words)["expired"]
    stock = original(name, lib)
    results = []
    for number in sorted({e["next"] for e in events}):
        old = replay(lib, stock, t, number, independent=False)
        new = replay(lib, stock, t, number, independent=True)
        tx = t.tx[number][5]
        results.append(dict(command=number, stock=old, independent=new,
                            next_decoded_before_dispatch=t.rx[new + 1][16] < tx,
                            locked_lead_ns=tx - t.rx[new][17]))
    for mode in ("generation", "stop", "stale"):
        replay(lib, stock, t, results[0]["command"],
               independent=mode != "generation", interrupt=mode)
    return results


def profile(lib, name):
    from m2_step_timing import PAUSES, StepTiming
    t = Timeline(name)
    events = analyze(t.rows, list(t.tx.values()), t.words)["expired"]
    result = []
    for number in sorted({e["next"] for e in events}):
        for independent in (False, True):
            baseline = []
            replay(lib, original(name, lib), t, number, independent=independent,
                   packets=baseline)
            for pause in PAUSES if number in (1474, 1496) else ("none",):
                timing = StepTiming(pause)
                step = original(name, lib, timing, independent=independent)
                packets = []
                record = replay(lib, step, t, number, independent=independent,
                                timing=timing, packets=packets)
                require(len(baseline) == 1 and packets == baseline, "changed DISARM bytes")
                record["matched_bytes"] = len(baseline[0])
                result.append(dict(historical_command=number, **record))
    return result


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--profile-step", action="store_true")
    routine = profile if parser.parse_args().profile_step else run
    with ExitStack() as stack:
        runtime = load.runtime(stack, RT)
        print(json.dumps({name: routine(runtime, name)
                          for name in ("18-link-charged", "19-p0-watch")}, indent=2))
