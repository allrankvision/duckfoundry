"""Bound rt02 shadow dispatch vs local socket pressure. Local DISARM only."""

import argparse
import json
import socket
import struct
import tempfile
from contextlib import ExitStack
from time import monotonic_ns as now

import m2_shadow_load as shadow
from m2_host_timing import require
from verify_m2_stream import ARCHIVE, libraries


def run(lib, Bridge, case, legacy):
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
        c = lib.posture.PostureController(bridge, data_dir=lib.folder)
        c.attach_forward_avoidance(lib.guard(None))
        c.servo_feedback_log = lib.servo(lib.folder / "servo.log")
        stack.callback(c.servo_feedback_log.close)
        c.mode = "shadow"
        timer = c._m2_idle_clock = lib.timer(c)
        fence = c._m2_fence
        fence.bind_terminal(bridge)
        sock = transport._sock
        require(sock.gettimeout() is None, "blocking Bridge expected")
        # Test fixture only. Bound a blocking legacy send on Darwin.
        sock.setsockopt(
            socket.SOL_SOCKET, socket.SO_SNDTIMEO, struct.pack("ll", 0, 200000)
        )
        filled = 0
        if case in ("full", "drained", "persistent"):
            sock.setsockopt(
                socket.SOL_SOCKET, socket.SO_SNDTIMEO, struct.pack("ll", 0, 5000)
            )
            for size in (4096, 1):
                while filled < 16 * 1024 * 1024:
                    try:
                        n = sock.send(bytes(size), socket.MSG_DONTWAIT)
                    except BlockingIOError:
                        break
                    require(n > 0, "no progress")
                    filled += n
            require(0 < filled < 16 * 1024 * 1024, "saturation")

            sock.setsockopt(
                socket.SOL_SOCKET, socket.SO_SNDTIMEO, struct.pack("ll", 0, 200000)
            )

        def drain():
            left = filled
            while left:
                buf = peer.recv(min(left, 65536))
                require(buf and not any(buf), "filler mismatch")
                left -= len(buf)

        if case == "drained":
            drain()
        if case == "split":

            class Split:
                def __getattr__(self, name):
                    return getattr(sock, name)

                def send(self, data, flags=0):
                    return sock.send(data[:8], flags)

            transport._sock = Split()
        sample = 30000000
        c.receive(
            wire.STATE.pack(b"DQS2", 2, 225, 32767, 3000, sample, sample, *([0] * 58))
            + wire.KNEE_LOAD.pack(0xF000, 0, 0)
        )

        def frame(number, source):
            target = c.feedback.targets if source else c.policy.default_deg
            return protocol.pack_notification(
                "duck_command", (wire.encode_command(number, source, 0, target),)
            )

        pulse = frame(1, sample)
        start = now()
        result = "sent"
        try:
            timer.dispatch(now())
        except BlockingIOError:
            result = "full"
        except ConnectionError:
            result = "split"
        elapsed = now() - start
        sent = case in ("plain", "drained")
        blocked = case in ("full", "persistent")
        failure = case in ("split", "persistent")
        expected_result = "sent" if sent else ("full" if blocked else "split")
        require(
            result == expected_result and timer.sends == c.sent == int(sent),
            "dispatch",
        )
        seq = c.seq
        require(seq == int(legacy or not blocked), f"sequence {seq}")
        if case == "full":
            drain()
        start = now()
        try:
            c.stop()
        except (RuntimeError, ConnectionError):
            if not failure:
                raise
        stop_ns = now() - start
        if case == "persistent":
            drain()
        require(bool(fence.failed) == failure, "stop status")
        bridge.disconnect()
        raw = b""
        while buf := peer.recv(4096):
            raw += buf
        expected = (
            pulse[:8]
            if case == "split"
            else (pulse if sent else b"") + frame(seq + 1, 0)
        )
        if case == "persistent":
            expected = b""
        require(raw == expected, "unexpected peer bytes")
        return {
            "case": case,
            "dispatch_ns": elapsed,
            "stop_ns": stop_ns,
            "legacy": legacy,
            "filled": filled,
            "seq": seq,
            "terminal": None if fence.failed else seq + 1,
            "received": len(raw),
            "hardware_clearance": False,
        }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--legacy", action="store_true")
    args = parser.parse_args()
    Bridge, _ = libraries()
    with ExitStack() as stack:
        lib = shadow.runtime(stack, ARCHIVE, stop_fence=True)
        for _ in range(4):
            for case in ("plain", "drained", "full", "split", "persistent"):
                print(json.dumps(run(lib, Bridge, case, args.legacy)), flush=True)
