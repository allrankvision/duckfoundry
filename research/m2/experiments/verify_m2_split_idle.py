"""Pinned Bridge 0.5.0, local full-duplex socket, no router or real endpoints."""

import json
import socket
import sys
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from pathlib import Path

import m2_shadow_load as shadow
import m2_split_idle as split
from m2_host_timing import require

clock = time.monotonic_ns


def trial(lib, admitted, Bridge, codec, variant, case):
    import wire

    drop = case == "disconnect"
    with ExitStack() as stack:
        folder = stack.enter_context(tempfile.TemporaryDirectory(dir="/tmp"))
        listener = stack.enter_context(socket.socket(socket.AF_UNIX))
        path = str(Path(folder) / "peer")
        listener.bind(path)
        listener.listen(1)
        listener.settimeout(2)
        pool = stack.enter_context(ThreadPoolExecutor(3))
        b = Bridge("unix://" + path)
        stack.callback(b.disconnect)
        require(b.connect(timeout=2), "no link")
        peer = stack.enter_context(listener.accept()[0])
        listener.close()
        peer.settimeout(2)
        sending = threading.Event()
        started = threading.Event()
        complete = threading.Event()
        ns = {}
        calls = []

        class Sink:
            def notify(self, name, payload):
                cmd = wire.COMMAND.unpack(payload)
                require(name == "duck_command" and not cmd[4], "not DISARM")
                ordinary = bool(cmd[2])
                require(
                    c.lock._is_owned() == (ordinary and variant == "locked"),
                    "lock scope",
                )
                calls.append(payload)
                if ordinary:
                    ns["enter"] = clock()
                    sending.set()
                else:
                    ns["terminal"] = clock()
                b.notify(name, payload)
                ns["return" if ordinary else "done"] = clock()

        c = lib.posture.PostureController(Sink(), data_dir=lib.folder)
        c.attach_forward_avoidance(lib.guard(None))
        c.servo_feedback_log = lib.servo(lib.folder / "idle.log")
        stack.callback(c.servo_feedback_log.close)
        c.mode = "shadow"
        timer = lib.timer(c)
        c._m2_idle_clock = timer
        if variant == "split":
            timer.dispatch = split.SplitIdle(timer, admitted).dispatch
        sensors = list(shadow.SENSORS.iter_unpack(shadow.sample_block()))

        def frame(seq):
            vals = sensors[seq % len(sensors)]
            return wire.STATE.pack(
                b"DQS2",
                2,
                225,
                32767,
                seq,
                seq * 10000,
                seq * 10000,
                0,
                0,
                10000,
                0,
                0,
                0,
                0,
                *vals,
                *([0] * 15),
                *vals[6:],
            ) + wire.KNEE_LOAD.pack(0xF000, 0, 0)

        events = []

        def callback(raw):
            begin = clock()
            started.set()
            c.receive(raw)
            events.append([c.feedback.seq, begin, clock()])
            if len(events) == 9:
                complete.set()

        # Bypass router registration only. Real socket reader and serial dispatcher.
        b._connection._dispatcher.add("duck_state", callback)
        reader = codec.Unpacker(raw=False)
        pressure = None
        if case != "normal":
            pressure = pool.submit(b.notify, "local_fill", bytes(900000))
            first = peer.recv(1)
            require(first and not pressure.done(), "missing pressure")
            reader.feed(first)
        for seq in range(2990, 3001):
            c.receive(frame(seq))
        expected = wire.encode_command(1, 30000000, 0, c.feedback.targets)
        source_rx = round(c.rx_time * 1e9)
        normal = pool.submit(timer.dispatch, clock())
        require(sending.wait(1), "no ordinary send")
        for i in range(9):
            ns[str(i)] = clock()
            peer.sendall(
                codec.packb([2, "duck_state", [frame(3001 + i)]], use_bin_type=True)
            )
            if i == 0:
                require(started.wait(1), "no dispatch")
            time.sleep(0.010)
        ns["requested_stop"] = clock()
        stop = pool.submit(c.stop)
        require(c.stop_event.wait(1), "no stop")
        if case == "stalled":
            # No read, disconnect or transport intervention during observation.
            for delay in (0.075, 0.150, 0.250, 1.0):
                target = ns["requested_stop"] + int(delay * 1e9)
                time.sleep(max(0, (target - clock()) / 1e9))
                require(
                    not stop.done()
                    and not normal.done()
                    and not pressure.done()
                    and "terminal" not in ns,
                    "early return",
                )
                ns["held_" + str(delay)] = clock()
        if pressure is not None:
            require(
                not stop.done() and not normal.done() and not pressure.done(),
                "no overlap",
            )
        ns["drain"] = clock()
        packets = []
        if drop:
            peer.close()
        else:
            while len(packets) < 2:
                data = peer.recv(65536)
                require(data, "unexpected EOF")
                reader.feed(data)
                for msg in reader:
                    if msg[1] == "local_fill":
                        require(msg == [2, "local_fill", [bytes(900000)]], "bad fill")
                    else:
                        require(
                            msg[:2] == [2, "duck_command"] and len(msg[2]) == 1,
                            "unexpected message",
                        )
                        packets.append(msg[2][0])
        for task in (pressure, normal, stop):
            if task is not None:
                task.result(3)
        require(complete.wait(2), "feedback lost")
        timer.dispatch(clock())
        require(
            c._m2_fence.done
            and not c._m2_fence.failed
            and c.sent == 1
            and c.seq == 2
            and timer.sends == 1
            and timer.slot == 1500
            and len(calls) == 2
            and calls == [expected, wire.encode_command(2, 0, 0, c.policy.default_deg)]
            and (case == "normal" or ns["drain"] <= ns["return"])
            and ns["return"] <= ns["terminal"] <= ns["done"],
            "send order",
        )
        require(packets == ([] if drop else calls), "peer disagreement")
        require([e[0] for e in events] == list(range(3001, 3010)), "sequence")
        if variant == "split":
            require(
                timer.last_return_age_ns >= ns["return"] - source_rx
                and timer.last_return_age_ns <= ns["terminal"] - source_rx,
                "source age overwritten",
            )
        return {
            "case": case,
            "source_rx": source_rx,
            "variant": variant,
            "drop": drop,
            "events": events,
            "ns": ns,
            "before": sum(e[2] < ns["drain"] for e in events),
            "worst_ms": max(e[2] - ns[str(i)] for i, e in enumerate(events)) / 1e6,
            "blocked_ms": (ns["return"] - ns["enter"]) / 1e6,
            "peer_count": len(packets),
            "hardware_clearance": False,
        }


if __name__ == "__main__":
    root = Path(sys.argv[1])
    with ExitStack() as stack:
        lib = shadow.runtime(stack, root, stop_fence=True)
        import verify_m2_bridge_delivery as delivery

        Bridge, codec = delivery.load()
        admitted = split.derive(
            (root / "host/posture_cockpit.py").read_bytes(),
            lib.controller.encode_command,
            lib.controller.FEEDBACK_HOLD_S,
        )
        for case in ("normal", "drain", "disconnect", "stalled") * 3:
            for variant in (
                ("locked", "split") if case != "disconnect" else ("split", "locked")
            ):
                print(
                    json.dumps(trial(lib, admitted, Bridge, codec, variant, case)),
                    flush=True,
                )
