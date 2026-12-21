"""Pinned rt02 DISARM only. Disposable local Unix stream, no Router or device."""

import argparse
import gc
import json
import socket
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from time import monotonic_ns as ns

import m2_shadow_load as shadow
from m2_host_timing import require
from m2_socket_trace import Writes
from pip._vendor import msgpack
from verify_m2_stream import ARCHIVE, libraries

SAMPLE = 30_000_000


def trial(lib, Bridge, site, ms, candidate):
    import wire

    marks = {}
    entered = threading.Event()

    def pause():
        marks["pause"] = ns()
        entered.set()
        require(c.stop_event.wait(3), "missing stop")
        marks["hold"] = ns()
        time.sleep(ms / 1000)
        marks["resume"] = ns()

    class Socket(Writes):
        def send(self, view):
            if not self.rows:
                if site == "write":
                    pause()
                elif site == "partial":
                    n = super().send(view[:8])
                    # The active frame still includes the unsent tail.
                    start, end, _, chunk = self.rows[-1]
                    self.rows[-1] = (start, end, len(view), chunk)
                    pause()
                    return n
            return super().send(view)

    class Lock:
        def __enter__(self):
            stopping = threading.get_ident() == marks.get("stop_tid")
            if stopping:
                marks.setdefault("attempt", ns())
            lock.acquire()
            if stopping:
                marks.setdefault("acquired", ns())
            return self

        def __exit__(self, *args):
            lock.release()

        def __getattr__(self, name):
            return getattr(lock, name)

    def stop():
        marks["stop_tid"] = threading.get_ident()
        marks["request"] = ns()
        c.stop()
        marks["returned"] = ns()

    def receive():
        unpack = msgpack.Unpacker(raw=False)
        events = []
        while True:
            buf = peer.recv(4096)
            require(buf, "closed early")
            unpack.feed(buf)
            for packet in unpack:
                stamp = ns()
                require(packet[:2] == [2, "duck_command"], "unexpected method")
                (frame,) = packet[2]
                events.append((stamp, frame.hex()))
                if wire.COMMAND.unpack(frame)[2] == 0:
                    return events

    with ExitStack() as stack:
        folder = stack.enter_context(tempfile.TemporaryDirectory(dir="/tmp"))
        path = folder + "/sock"
        listener = stack.enter_context(
            socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        )
        listener.bind(path)
        listener.listen(1)
        listener.settimeout(3)
        bridge = Bridge("unix://" + path)
        stack.callback(bridge.disconnect)
        require(bridge.connect(timeout=2), "disconnected")
        peer = stack.enter_context(listener.accept()[0])
        peer.settimeout(3)
        transport = bridge._connection._transport
        writes = Socket(transport._sock)
        transport._sock = writes
        c = lib.posture.PostureController(bridge, data_dir=lib.folder)
        c.attach_forward_avoidance(lib.guard(None))
        c.servo_feedback_log = lib.servo(lib.folder / "servo.log")
        stack.callback(c.servo_feedback_log.close)
        tape = lib.tape()
        tape.attach(c)
        stack.callback(gc.callbacks.remove, tape.collection_event)
        timer = lib.timer(c)
        c._m2_idle_clock = timer
        c.mode = "shadow"
        lock = c.lock
        c.lock = Lock()
        original = c._send_motion_locked

        def dispatch(*args):
            if site == "entry":
                pause()
            return original(*args)

        c._send_motion_locked = dispatch
        signal = c.stop_event.set

        def notify():
            marks.setdefault("signal", ns())
            signal()

        c.stop_event.set = notify
        with ThreadPoolExecutor(3) as pool:
            reader = pool.submit(receive)
            c.receive(
                wire.STATE.pack(
                    b"DQS2", 2, 225, 32767, 3000, SAMPLE, SAMPLE, *([0] * 58)
                )
                + wire.KNEE_LOAD.pack(0xF000, 0, 0)
            )
            worker = pool.submit(timer.dispatch, ns())
            require(entered.wait(2), "no pause")
            closer = pool.submit(stop)
            worker.result(5)
            closer.result(5)
            events = reader.result(5)
        require(
            c.mode == "off" and not (timer.error or c.last_error or tape.error),
            "controller error",
        )
        marks.pop("stop_tid")
        return {
            "candidate": candidate,
            "site": site,
            "ms": ms,
            "marks": marks,
            "writes": writes.rows,
            "peer": events,
            "seq": c.seq,
        }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--candidate", action="store_true")
    parser.add_argument("--repeat", type=int, default=1)
    args = parser.parse_args()
    Bridge, _ = libraries()
    with ExitStack() as stack:
        lib = shadow.runtime(stack, ARCHIVE, stop_fence=args.candidate)
        for _ in range(args.repeat):
            for site in ("entry", "write", "partial"):
                for ms in (0, 36, 80):
                    print(
                        json.dumps(trial(lib, Bridge, site, ms, args.candidate)),
                        flush=True,
                    )
