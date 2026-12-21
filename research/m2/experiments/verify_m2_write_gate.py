"""Isolated Bridge reconnect and rt02 split DISARM integration."""

import json
import select
import socket
import sys
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from pathlib import Path
from unittest.mock import patch

import m2_shadow_load as shadow
import m2_split_idle as split
from m2_host_timing import require
from m2_idle_origin import IdleOrigin
from m2_link_generation import capture
from m2_write_gate import WriteGate

clock = time.monotonic_ns


def trial(lib, Bridge, codec, derived, case):
    import wire
    from router_bridge import connection

    with ExitStack() as stack:
        path = stack.enter_context(tempfile.TemporaryDirectory(dir="/tmp")) + "/router"

        class Local(connection.Transport):
            @classmethod
            def connect(cls, kind, addr):
                require(kind == "unix" and addr == path, "private peer only")
                link = super().connect(kind, addr)
                link._sock.setblocking(False)
                return link

            def recv(self, size):
                while True:
                    try:
                        return self._sock.recv(size)
                    except BlockingIOError:
                        select.select([self._sock], [], [], 0.03)

        stack.enter_context(patch.object(connection, "Transport", Local))
        listener = stack.enter_context(socket.socket(socket.AF_UNIX))
        listener.bind(path)
        listener.listen(2)
        listener.settimeout(6)
        if case == "fast":
            stack.enter_context(patch.object(connection, "_reconnect_delay", 0.005))
        bridge = Bridge("unix://" + path)
        stack.callback(bridge.disconnect)
        conn = bridge._connection
        require(bridge.connect(timeout=2), "no link")
        peer = stack.enter_context(listener.accept()[0])
        link = capture(conn)
        pool = stack.enter_context(ThreadPoolExecutor(2))
        release = threading.Event()
        stack.callback(release.set)
        base_release = threading.Event() if case == "buffer" else release
        stack.callback(base_release.set)
        entered = [threading.Event(), threading.Event()]
        recorded = {}

        class Base:
            def notify(self, name, payload):
                require(
                    name == "duck_command" and wire.COMMAND.unpack(payload)[4] == 0,
                    "mode",
                )

                entered[0].set()
                require(base_release.wait(8), "base wait")
                bridge.notify(name, payload)
                recorded["base_done_ms"] = (clock() - events[0]) / 1e6

        class Checked(WriteGate):
            def commit(self, source, arrival, data):
                entered[1].set()
                require(release.wait(8), "gate wait")
                recorded["check_ms"] = (clock() - arrival) / 1e6
                result = super().commit(source, arrival, data)
                recorded["done_ms"] = (clock() - arrival) / 1e6
                return result

        attempts = []
        guards = []
        senders = []
        for i in range(2):
            c = lib.posture.PostureController(Base(), data_dir=lib.folder)
            c.attach_forward_avoidance(lib.guard(None))
            c.servo_feedback_log = lib.servo(lib.folder / (str(i) + ".log"))
            stack.callback(c.servo_feedback_log.close)
            c.mode = "shadow"
            c.seq = i * 100
            c._m2_idle_clock = timer = lib.timer(c)
            g = IdleOrigin(timer, conn)
            if i:
                c.bridge = gate = Checked(g, attempts)
            guards.append(g)
            senders.append(split.SplitIdle(timer, derived[i]))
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
        done = threading.Event()
        submit = conn._dispatcher.submit

        def stamped(fn, name, msgid, params):
            return submit(fn, name, msgid, [capture(conn), clock(), *params])

        def handler(origin, arrival, raw):
            require(
                all(g.receive(origin, arrival, raw) for g in guards),
                "feedback rejected",
            )
            events.append(arrival)
            done.set()

        conn._dispatcher.submit = stamped
        conn._dispatcher.add("duck_state", handler)

        def push(seq):
            done.clear()
            peer.sendall(
                codec.packb([2, "duck_state", [frame(seq)]], use_bin_type=True)
            )
            require(done.wait(2), "callback failed")

        push(3000)
        jobs = [pool.submit(s.dispatch, clock()) for s in senders]
        require(all(e.wait(2) for e in entered), "not admitted")
        push(3002)
        if case in ("switch", "fast"):
            peer.close()
            peer = stack.enter_context(listener.accept()[0])
            peer.settimeout(2)
            reader = codec.Unpacker(raw=False)
            while True:
                data = peer.recv(4096)
                require(data, "lost registration")
                reader.feed(data)
                req = next(reader, None)
                if req is not None:
                    break
            require(
                req[0] == 0 and req[2:] == ["$/register", ["duck_state"]],
                "registration",
            )
            peer.sendall(codec.packb([1, req[1], None, None], use_bin_type=True))
            require(capture(conn) is not link, "no replacement")
            push(3004)
        elif case == "buffer":
            # Keep the baseline outside the blocked transport until the trial
            # finishes, to avoid its blocking-mode library closing the socket.
            filled = 0
            while True:
                try:
                    filled += link._sock.send(bytes(4096))
                except BlockingIOError:
                    break
            release.set()
            jobs[1].result(2)
            peer.settimeout(2)
            require(peer.recv(filled, socket.MSG_WAITALL) == bytes(filled), "fill")
            base_release.set()
        elif case == "lock":
            with link._send_lock:
                release.set()
                time.sleep(0.105)
        elif case == "stop":
            for g in guards:
                g.timer.c.stop_event.set()
        elif case == "pause":
            time.sleep(0.105)
        release.set()
        for j in jobs:
            j.result(2)
        first_result = gate.result
        first_record = recorded.copy()
        require(
            [g.timer.c.sent for g in guards] == [1, int(case == "normal")],
            "bad accounting",
        )
        require(
            guards[1].timer.c.seq == 100 + int(case == "normal"),
            "unused sequence spent",
        )
        time.sleep(0.02)
        push(3006)
        senders[1].dispatch(clock())
        bridge.disconnect()
        peer.settimeout(2)
        raw = bytearray()
        while data := peer.recv(4096):
            raw.extend(data)
        unpacker = codec.Unpacker(raw=False)
        unpacker.feed(raw)
        rows = list(unpacker)
        require(
            raw == b"".join(codec.packb(r, use_bin_type=True) for r in rows),
            "partial packet",
        )
        cmds = [wire.COMMAND.unpack(r[2][0]) for r in rows]
        follow = [c[1] for c in cmds if c[2] == 30060000 and c[4] == 0]
        require(
            follow == ([] if case == "stop" else [101 + int(case == "normal")]),
            "followup",
        )
        if follow:
            require(cmds[-1][2] == 30060000, "order")
            cmds.pop()
        ids = sorted(c[1] for c in cmds)
        require(all(c[2] == 30000000 and c[4] == 0 for c in cmds), "retagged")
        require(
            ids == ([1, 101] if case == "normal" else [1]),
            "unexpected output " + repr(ids),
        )
        require(
            first_result
            == {
                "normal": "queued",
                "lock": "expired",
                "pause": "expired",
                "stop": "stopped",
                "switch": "expired",
                "fast": "replaced",
                "buffer": "expired",
            }[case],
            first_result,
        )
        require(
            [g.timer.c.sent for g in guards]
            == [1, int(case == "normal") + len(follow)],
            "bad accounting",
        )
        return {
            **first_record,
            "attempts": attempts,
            # The baseline emits seq 1. Keep only the checked sender stream.
            "peer_packets": [
                r[2][0].hex() for r in rows if wire.COMMAND.unpack(r[2][0])[1] != 1
            ],
            "follow": follow,
            "case": case,
            "first": events[0],
            "updates": len(events) - 1,
            "result": first_result,
            "peer_ids": ids,
            "hardware_clearance": False,
        }


if __name__ == "__main__":
    root = Path(sys.argv[1])
    with ExitStack() as stack:
        lib = shadow.runtime(stack, root, stop_fence=True)
        import verify_m2_bridge_delivery as delivery

        Bridge, codec = delivery.load()
        derived = [
            split.derive(
                (root / "host/posture_cockpit.py").read_bytes(),
                lib.controller.encode_command,
                lib.controller.FEEDBACK_HOLD_S,
                bind_source=i,
            )
            for i in (False, True)
        ]
        for case in ("normal", "lock", "pause", "stop", "switch", "fast", "buffer") * 4:
            print(json.dumps(trial(lib, Bridge, codec, derived, case)), flush=True)
