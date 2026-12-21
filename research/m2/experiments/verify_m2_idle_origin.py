"""Same inbound notifications, two rt02 shadow clocks, one private Unix router."""

import json
import socket
import sys
import tempfile
import threading
import time
from contextlib import ExitStack
from pathlib import Path

import m2_shadow_load as shadow
from m2_host_timing import require
from m2_idle_origin import IdleOrigin
from m2_link_generation import capture

clock = time.monotonic_ns


def trial(lib, Bridge, codec, reset):
    import wire

    with ExitStack() as stack:
        path = stack.enter_context(tempfile.TemporaryDirectory(dir="/tmp")) + "/router"
        listener = stack.enter_context(socket.socket(socket.AF_UNIX))
        listener.bind(path)
        listener.listen(2)
        listener.settimeout(7)
        bridge = Bridge("unix://" + path)
        stack.callback(bridge.disconnect)
        conn = bridge._connection
        require(bridge.connect(timeout=2), "no link")
        old = stack.enter_context(listener.accept()[0])
        sent = []

        class Sink:
            def __init__(self, key):
                self.key = key

            def notify(self, name, payload):
                cmd = wire.COMMAND.unpack(payload)
                require(
                    name == "duck_command" and cmd[4] == 0 and cmd[2] != 0,
                    "unexpected output",
                )
                sent.append((self.key, cmd[2], payload))
                bridge.notify(name, payload)

        timers = []
        for key in ("base", "checked"):
            c = lib.posture.PostureController(Sink(key), data_dir=lib.folder)
            c.attach_forward_avoidance(lib.guard(None))
            c.servo_feedback_log = lib.servo(lib.folder / (key + ".log"))
            stack.callback(c.servo_feedback_log.close)
            c.mode = "shadow"
            c.seq = 100 if key == "checked" else 0
            c._m2_idle_clock = lib.timer(c)
            timers.append(c._m2_idle_clock)
        base, checked = timers
        guard = IdleOrigin(checked, conn)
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
        submit = conn._dispatcher.submit
        waiting = threading.Event()
        release = threading.Event()
        stack.callback(release.set)
        done = threading.Event()

        def stamped(fn, name, msgid, params):
            return submit(fn, name, msgid, [capture(conn), clock(), *params])

        def handler(origin, arrival, raw):
            seq = wire.STATE.unpack_from(raw)[4]
            if seq in (2998, 3002, 3006):
                waiting.set()
                require(release.wait(8), "missing release")
            base.c.receive(raw)
            accepted = guard.receive(origin, arrival, raw)
            events.append([seq, (clock() - arrival) / 1e6, accepted])
            done.set()

        conn._dispatcher.submit = stamped
        conn._dispatcher.add("duck_state", handler)

        def push(peer, seq):
            done.clear()
            waiting.clear()
            release.clear()
            peer.sendall(
                codec.packb([2, "duck_state", [frame(seq)]], use_bin_type=True)
            )
            if seq in (2998, 3002, 3006):
                require(waiting.wait(2), "no delay")
            else:
                require(done.wait(2), "missing sample")

        results = {}

        def dispatch(label):
            i = len(sent)
            ages = [
                round((clock() - round(t.c.rx_time * 1e9)) / 1e6, 3) for t in timers
            ]
            base.dispatch(clock())
            guard.dispatch(clock())
            results[label] = [ages, [(k, s) for k, s, _ in sent[i:]]]

        push(old, 2998)
        time.sleep(0.046)
        release.set()
        require(done.wait(2), "queue and cache")
        time.sleep(0.046)
        dispatch("combined")
        time.sleep(0.025)
        push(old, 3000)
        dispatch("initial")
        push(old, 3002)
        time.sleep(0.11)
        release.set()
        require(done.wait(2), "same link")
        dispatch("delayed")
        time.sleep(0.025)
        push(old, 3004)
        push(old, 3006)
        old.close()
        new = stack.enter_context(listener.accept()[0])
        listener.close()
        new.settimeout(3)
        reader = codec.Unpacker(raw=False)
        while True:
            raw = new.recv(4096)
            require(raw, "no registration")
            reader.feed(raw)
            req = next(reader, None)
            if req is not None:
                break
        require(
            req[0] == 0 and req[2:] == ["$/register", ["duck_state"]],
            "wrong registration",
        )
        new.sendall(codec.packb([1, req[1], None, None], use_bin_type=True))
        boundary = len(sent)
        dispatch("cached")
        release.set()
        require(done.wait(2), "old callback")
        dispatch("reconnected")
        time.sleep(0.025)
        push(new, 2 if reset else 3008)
        dispatch("fresh")
        require((checked.c.generation != guard.generation) == reset, "generation")
        slots_at_restart = [t.slot for t in timers]
        time.sleep(0.025)
        # Deliberate gap simulates later counter catch-up, not real elapsed time.
        push(new, 3010)
        dispatch("later")
        bridge.disconnect()
        wire_bytes = bytearray()
        while data := new.recv(4096):
            wire_bytes.extend(data)
        expected = b"".join(
            codec.packb([2, "duck_command", [p]], use_bin_type=True)
            for _, _, p in sent[boundary:]
        )
        require(wire_bytes == expected, "new peer mismatch")
        require(
            [x[2] for x in events] == [True, True, False, True, False, True, True],
            "admission",
        )
        for label, sources in {
            "later": [("base", 30100000)]
            if reset
            else [("base", 30100000), ("checked", 30100000)],
            "combined": [("base", 29980000)],
            "initial": [("base", 30000000), ("checked", 30000000)],
            "cached": [],
            "delayed": [("base", 30020000)],
            "reconnected": [("base", 30060000)],
            "fresh": [] if reset else [("base", 30080000), ("checked", 30080000)],
        }.items():
            require(results[label][1] == sources, "wrong dispatch: " + repr(results))
        return {
            "reset": reset,
            "slots_at_restart": slots_at_restart,
            "slots": [t.slot for t in timers],
            "feedback": [t.c.feedback.seq for t in timers],
            "events": events,
            "results": results,
            "new_link": [[k, s] for k, s, _ in sent[boundary:]],
            "hardware_clearance": False,
        }


if __name__ == "__main__":
    with ExitStack() as stack:
        lib = shadow.runtime(stack, Path(sys.argv[1]), stop_fence=True)
        import verify_m2_bridge_delivery as delivery

        bridge, codec = delivery.load()
        for reset in (False, True) * 4:
            print(json.dumps(trial(lib, bridge, codec, reset)), flush=True)
