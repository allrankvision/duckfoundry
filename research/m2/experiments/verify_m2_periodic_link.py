"""One bound rt02 shadow pulse across a real local Bridge reconnect. DISARM only."""

import argparse
import json
import socket
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from types import SimpleNamespace
from unittest.mock import patch

import m2_host_timing as timing
import m2_shadow_load as shadow
from m2_host_timing import require
from m2_link_generation import capture
from m2_stock_compact import Journal
from verify_m2_stream import ARCHIVE, libraries


def trial(lib, Bridge, case, legacy, mode):
    import wire
    from router_bridge import protocol

    with ExitStack() as stack:
        directory = stack.enter_context(tempfile.TemporaryDirectory(dir="/tmp"))
        path = directory + "/peer"
        listener = stack.enter_context(socket.socket(socket.AF_UNIX))
        listener.bind(path)
        listener.listen(2)
        listener.settimeout(7)
        pool = stack.enter_context(ThreadPoolExecutor(1))
        bridge = Bridge("unix://" + path)
        stack.callback(bridge.disconnect)
        require(bridge.connect(timeout=2), "initial connect")
        old = stack.enter_context(listener.accept()[0])
        old.settimeout(2)
        conn = bridge._connection
        first = capture(conn)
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
            c._m2_compact = SimpleNamespace(tag=b"trial", log=Journal(1))
        entered, release = threading.Event(), threading.Event()
        stack.callback(release.set)
        original = first._sock
        sample = 30000000
        c.receive(
            wire.STATE.pack(b"DQS2", 2, 225, 32767, 3000, sample, sample, *([0] * 58))
            + wire.KNEE_LOAD.pack(0xF000, 0, 0)
        )

        def packet(number, source):
            return protocol.pack_notification(
                "duck_command",
                (
                    wire.encode_command(
                        number,
                        source,
                        0,
                        c.feedback.targets if source else c.policy.default_deg,
                    ),
                ),
            )

        pulse = packet(1, sample)

        def pause():
            entered.set()
            require(release.wait(9), "stalled reconnect")

        def delay_encode(*args):
            frame = wire.encode_command(*args)
            if case == "encoded" and args[1]:
                pause()
            return frame

        class DelayedSocket:
            def __getattr__(self, name):
                return getattr(original, name)

            def send(self, data, *args):
                if case == "late_error":
                    pause()
                n = original.send(data, *args)
                if case == "late_success":
                    pause()
                return n

        def dispatch():
            try:
                timer.dispatch(time.monotonic_ns())
            except ConnectionError:
                return "error"
            return "sent" if timer.sends else "refused"

        first._sock = DelayedSocket()
        with patch.object(lib.controller, "encode_command", delay_encode):
            task = pool.submit(dispatch)
            if case != "stable":
                require(entered.wait(2), "pulse did not reach pause")
                if case == "late_success":
                    require(
                        old.recv(len(pulse), socket.MSG_WAITALL) == pulse, "old peer"
                    )
                old.close()
                peer = stack.enter_context(listener.accept()[0])
                peer.settimeout(2)
                require(
                    conn.wait_connected(2) and capture(conn) is not first,
                    "no reconnect",
                )
                release.set()
            else:
                peer = old
            listener.close()
            result = task.result(2)
        if mode != "plain":
            trace = c._m2_trace
            require(trace.count == 2 and not trace.lost, "missing dispatch")
            record = timing.Event(
                *timing.ROW.unpack_from(trace.data, timing.HEAD.size + timing.ROW.size)
            )
            require(
                record.kind == timing.TX
                and record.outcome
                == (timing.SENT if case == "stable" else timing.FAILED),
                "trace outcome",
            )
        if mode == "compact":
            (entry,) = c._m2_compact.log.records()
            require(
                entry[0] == 1 and entry[-1] == int(case == "stable"), "compact outcome"
            )
        active = conn.wait_connected(0)
        cancelled = c.stop_event.is_set()
        count = c.seq
        try:
            c.stop()
            stop = "returned"
        except ConnectionError:
            stop = "failed"
        bridge.disconnect()
        data = b""
        while buf := peer.recv(4096):
            data += buf
        ordinary = case == "stable" or (legacy and case == "encoded")
        expected = (pulse if ordinary else b"") + (
            packet(count + 1, 0) if active else b""
        )
        require(data == expected and c.seq == count + 1, "unexpected bytes or sequence")
        require(active == (not legacy or case != "late_error"), "active link")
        require(
            count == int(legacy or case != "encoded"), "unexpected sequence reservation"
        )
        require(cancelled == (not legacy and case != "stable"), "wrong stop signal")
        require(timer.sends == c.sent == int(legacy or case == "stable"), "send count")
        require((stop == "returned") == (case == "stable"), "terminal scope")
        return {
            "case": case,
            "legacy": legacy,
            "dispatch": result,
            "reserved": count,
            "cancelled": cancelled,
            "peer_pulse": ordinary,
            "terminal_received": active,
            "terminal_scope": stop,
            "hardware_clearance": False,
        }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--legacy", action="store_true")
    parser.add_argument(
        "--mode", choices=("plain", "trace", "compact"), default="plain"
    )
    args = parser.parse_args()
    require(not args.legacy or args.mode == "plain", "legacy mode")
    Bridge, _ = libraries()
    with ExitStack() as stack:
        lib = shadow.runtime(
            stack,
            ARCHIVE,
            stop_fence=args.mode == "plain",
            owner=args.mode != "plain",
            compact=args.mode == "compact",
        )
        for case in ("stable", "encoded", "late_error", "late_success"):
            print(
                json.dumps(trial(lib, Bridge, case, args.legacy, args.mode)), flush=True
            )
