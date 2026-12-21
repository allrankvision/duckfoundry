"""Bound rt02 shadow dispatch vs occupied native send lock. Local DISARM only."""

import argparse
import json
import socket
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from time import monotonic_ns as now
from types import SimpleNamespace

import m2_host_timing as timing
import m2_shadow_load as shadow
from m2_host_timing import require
from m2_stock_compact import Journal
from verify_m2_stream import ARCHIVE, libraries


class Gate:
    def __init__(self, lock):
        self.lock = lock
        self.waiting = threading.Event()

    def acquire(self, *args, **kw):
        self.waiting.set()
        return self.lock.acquire(*args, **kw)

    def release(self):
        self.lock.release()

    def __enter__(self):
        self.acquire()

    def __exit__(self, *args):
        self.release()


def run(lib, Bridge, ms, cancel, legacy, mode):
    import wire
    from router_bridge import protocol

    with ExitStack() as stack:
        path = stack.enter_context(tempfile.TemporaryDirectory(dir="/tmp")) + "/peer"
        listener = stack.enter_context(socket.socket(socket.AF_UNIX))
        listener.bind(path)
        listener.listen(1)
        listener.settimeout(3)
        bridge = Bridge("unix://" + path)
        stack.callback(bridge.disconnect)
        require(bridge.connect(timeout=2), "initial connect")
        peer = stack.enter_context(listener.accept()[0])
        listener.close()
        peer.settimeout(2)
        transport = bridge._connection._transport
        gate = Gate(transport._send_lock)
        transport._send_lock = gate
        c = lib.posture.PostureController(bridge, data_dir=lib.folder)
        c.attach_forward_avoidance(lib.guard(None))
        c.servo_feedback_log = lib.servo(lib.folder / "servo.log")
        stack.callback(c.servo_feedback_log.close)
        c.mode = "shadow"
        timer = c._m2_idle_clock = lib.timer(c)
        fence = c._m2_fence
        fence.bind_terminal(bridge)
        if mode != "plain":
            c._m2_trace = timing.Trace(c.lock, capacity=4)
        if mode == "compact":
            c._m2_compact = SimpleNamespace(tag=b"test", log=Journal(1))
        sample = 30000000
        writes = []
        sock = transport._sock

        class Recorder:
            def __getattr__(self, name):
                return getattr(sock, name)

            def send(self, data, *args):
                begin = now()
                n = sock.send(data, *args)
                writes.append((begin, bytes(data[:n])))
                return n

        transport._sock = Recorder()

        def dispatch():
            try:
                timer.dispatch(now())
            except TimeoutError:
                return "expired", now()
            return ("sent" if timer.sends else "cancelled"), now()

        with ThreadPoolExecutor(2) as pool:
            with gate.lock:
                c.receive(
                    wire.STATE.pack(
                        b"DQS2", 2, 225, 32767, 3000, sample, sample, *([0] * 58)
                    )
                    + wire.KNEE_LOAD.pack(0xF000, 0, 0)
                )
                received = round(c.rx_time * 1e9)
                tx = pool.submit(dispatch)
                require(gate.waiting.wait(1), "no lock attempt")
                if cancel:
                    stop = pool.submit(c.stop)
                    require(c.stop_event.wait(1), "missing stop")
                start = now()
                time.sleep(ms / 1000)
                end = now()
            result, done = tx.result(2)
            if cancel:
                stop.result(2)
            else:
                c.stop()
        require(not fence.failed and fence.terminal_current(bridge), "stop failed")
        bridge.disconnect()
        raw = b""
        while buf := peer.recv(4096):
            raw += buf
        sent = legacy or (ms < 75 and not cancel)
        expected = "sent" if sent else ("cancelled" if cancel else "expired")
        require(
            result == expected
            and timer.sends == c.sent == int(sent)
            and c.seq == 1 + int(sent),
            "dispatch outcome",
        )

        if mode != "plain":
            trace = c._m2_trace
            require(trace.count == 2 and not trace.lost, "trace count")
            record = timing.Event(
                *timing.ROW.unpack_from(trace.data, timing.HEAD.size + timing.ROW.size)
            )
            require(
                record.kind == timing.TX
                and record.outcome
                == {
                    "sent": timing.SENT,
                    "cancelled": timing.REJECTED,
                    "expired": timing.FAILED,
                }[result],
                "trace result",
            )
            if cancel:
                require(
                    not (record.begin or record.end or record.command),
                    "phantom interval",
                )
        if mode == "compact":
            (entry,) = c._m2_compact.log.records()
            require(entry[0] == 1 and entry[-1] == int(sent), "journal result")

        def frame(number, source):
            target = c.feedback.targets if source else c.policy.default_deg
            return protocol.pack_notification(
                "duck_command", (wire.encode_command(number, source, 0, target),)
            )

        pulse = frame(1, sample) if sent else b""
        require(
            raw == b"".join(b for _, b in writes) == pulse + frame(c.seq, 0),
            "different bytes",
        )
        require(writes[0][0] >= end, "bypassed send lock")
        return {
            "legacy": legacy,
            "ms": ms,
            "cancel": cancel,
            "result": result,
            "held_ns": end - start,
            "tx_after_release_ns": done - end,
            "tx_from_hold_ns": done - start,
            "write_age_ns": writes[0][0] - received if sent else None,
            "terminal_seq": c.seq,
            "terminal_received": True,
            "hardware_clearance": False,
        }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--legacy", action="store_true")
    parser.add_argument(
        "--mode", choices=("plain", "trace", "compact"), default="plain"
    )
    args = parser.parse_args()
    require(not args.legacy or args.mode == "plain", "baseline mode")
    Bridge, _ = libraries()
    with ExitStack() as stack:
        lib = shadow.runtime(
            stack,
            ARCHIVE,
            stop_fence=args.mode == "plain",
            owner=args.mode != "plain",
            compact=args.mode == "compact",
        )
        for _ in range(4):
            for ms, cancel in (
                (0, False),
                (25, False),
                (95, False),
                (25, True),
                (95, True),
            ):
                print(
                    json.dumps(run(lib, Bridge, ms, cancel, args.legacy, args.mode)),
                    flush=True,
                )
