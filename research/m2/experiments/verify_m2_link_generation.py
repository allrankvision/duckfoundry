"""Real automatic reconnect to an ephemeral local Unix listener. DISARM only."""

import json
import socket
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from types import MethodType

from m2_host_timing import require
from m2_link_generation import capture, drop_current, publish
from verify_m2_bridge_delivery import command, load


class Gate:
    def __init__(self, lock):
        self.lock = lock
        self.entered = threading.Event()
        self.release = threading.Event()

    def __enter__(self):
        self.entered.set()
        require(self.release.wait(12), "old writer not released")
        self.lock.acquire()

    def __exit__(self, *args):
        self.lock.release()


def trial(bridge_class, codec, guarded, late):
    with ExitStack() as stack:
        path = stack.enter_context(tempfile.TemporaryDirectory(dir="/tmp")) + "/router"
        listener = stack.enter_context(socket.socket(socket.AF_UNIX))
        listener.bind(path)
        listener.listen(2)
        listener.settimeout(7)
        pool = stack.enter_context(ThreadPoolExecutor(1))
        bridge = bridge_class("unix://" + path)
        stack.callback(bridge.disconnect)
        conn = bridge._connection
        if guarded:
            conn._drop_transport = MethodType(drop_current, conn)
        require(bridge.connect(timeout=2), "initial connect")
        old = stack.enter_context(listener.accept()[0])
        first = capture(conn)
        gate = Gate(first._send_lock)
        first._send_lock = gate
        stack.callback(gate.release.set)
        out = []
        arrived = threading.Event()
        resume = threading.Event()
        stack.callback(resume.set)
        finished = threading.Event()
        queued = threading.Event()
        submit = conn._dispatcher.submit

        def handler(origin, value):
            if value == 1:
                arrived.set()
                require(resume.wait(12), "callback held")
            if guarded:
                publish(conn, origin, out, value)
            else:
                out.append(value)
            if value == 3:
                finished.set()

        def stamped(fn, name, msgid, params):
            ok = submit(fn, name, msgid, [capture(conn), *params])
            if params == [2] and ok:
                queued.set()
            return ok

        conn._dispatcher.submit = stamped
        conn._dispatcher.add("sample", handler)

        def packet(n):
            return codec.packb([2, "sample", [n]], use_bin_type=True)

        old.sendall(packet(1) + packet(2))
        require(arrived.wait(2) and queued.wait(2), "callback not queued")
        task = pool.submit(bridge.notify, "duck_command", command(1, 10000))
        require(gate.entered.wait(2), "writer did not start")
        began = time.monotonic_ns()
        old.close()
        if not late:
            gate.release.set()
            task.result(2)
        new = stack.enter_context(listener.accept()[0])
        new.settimeout(3)
        listener.close()
        reader = codec.Unpacker(raw=False)
        while True:
            raw = new.recv(4096)
            require(raw, "lost registration")
            reader.feed(raw)
            req = next(reader, None)
            if req is not None:
                break
        require(
            req[0] == 0 and req[2:] == ["$/register", ["sample"]], "wrong registration"
        )
        new.sendall(codec.packb([1, req[1], None, None], use_bin_type=True))
        limit = time.monotonic() + 1
        while "sample" not in conn._registered and time.monotonic() < limit:
            time.sleep(0.001)
        require("sample" in conn._registered, "registration incomplete")
        second = capture(conn)
        require(second is not None and second is not first, "not replaced")
        elapsed = (time.monotonic_ns() - began) / 1e6
        bridge.notify("duck_command", command(2, 20000))
        gate.release.set()
        task.result(2)
        flag = conn.wait_connected(0)
        require(conn._transport is second, "new link gone")
        resume.set()
        new.sendall(packet(3))
        require(finished.wait(2), "reader failed")
        require(
            bridge.notify("duck_command", command(3, 0)) is None,
            "unexpected notify return",
        )
        bridge.disconnect()
        wire = bytearray()
        while data := new.recv(4096):
            wire.extend(data)
        reader.feed(wire)
        frames = list(reader)
        ids = [2, 3] if guarded or not late else [2]
        expected = [
            [2, "duck_command", [command(i, 20000 if i == 2 else 0)]] for i in ids
        ]
        require(
            bytes(wire)
            == b"".join(codec.packb(pkt, use_bin_type=True) for pkt in expected),
            "partial payload",
        )
        require(frames == expected, "unexpected packets " + repr(frames))
        require(
            flag == (guarded or not late) and out == ([3] if guarded else [1, 2, 3]),
            "unexpected state",
        )
        return {
            "guarded": guarded,
            "late": late,
            "reconnect_ms": elapsed,
            "flag": flag,
            "published": out,
            "received": ids,
            "hardware_clearance": False,
        }


if __name__ == "__main__":
    bridge, codec = load()
    for late in (True, False) * 4:
        for guarded in (False, True):
            print(json.dumps(trial(bridge, codec, guarded, late)), flush=True)
