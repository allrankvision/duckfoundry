"""Private Unix DISARM trial. Caller supplies a dedicated nonblocking transport."""

import socket
import time
from contextlib import ExitStack

from m2_shadow_load import COMMAND


class WriteGate:
    def __init__(self, guard, audit=None):
        self.audit = audit
        self.guard = guard
        self.result = None

    def bind(self, fb):
        g = self.guard
        c = g.timer.c
        if (
            not c.lock._is_owned()
            or c.feedback is not fb
            or g.feedback is not fb
            or c.generation != g.generation
            or not g.eligible(g.origin, g.arrival)
        ):
            self.result = "invalid_origin"
            return None
        link = g.origin
        arrival = g.arrival
        if link._sock.family != socket.AF_UNIX or link._sock.getblocking():
            raise ValueError("only local nonblocking trial")

        def write(packet):
            from router_bridge import protocol

            cmd = COMMAND.unpack(packet)
            if cmd[0] != b"DQC1" or cmd[2] != fb.sample_us or not cmd[2] or cmd[4] != 0:
                raise ValueError("expected ordinary DISARM")
            data = protocol.pack_notification("duck_command", (packet,))
            self.result = self.commit(link, arrival, data)
            if self.audit is not None:
                self.audit.append(
                    {
                        "attempt": len(self.audit) + 1,
                        "frame": fb.seq,
                        "arrival_ns": arrival,
                        "end_ns": time.monotonic_ns(),
                        "packet": packet.hex(),
                        "result": self.result,
                    }
                )
            if self.result in ("partial", "disconnected", "queued_late"):
                c.stop_event.set()
                link.close()
                raise OSError(self.result)
            return self.result == "queued"

        return write

    def commit(self, link, arrival, data):
        g = self.guard
        c = g.timer.c
        conn = g.connection
        deadline = arrival + 75_000_000
        while True:
            if c.stop_event.is_set():
                return "stopped"
            left = deadline - time.monotonic_ns()
            if left <= 0:
                return "expired"
            if not link._send_lock.acquire(timeout=min(left / 1e9, 0.002)):
                continue
            with ExitStack() as stack:
                stack.callback(link._send_lock.release)
                for lock in (c.lock, conn._transport_lock):
                    if not lock.acquire(False):
                        break
                    stack.callback(lock.release)
                else:
                    if (
                        conn._transport is not link
                        or not conn._is_connected_flag.is_set()
                    ):
                        return "replaced"
                    if (
                        c.generation != g.generation
                        or c.mode != "shadow"
                        or c.arm_pending
                        or c.bridge is not self
                        or c.bridge_recovery is not None
                        or c.feedback is None
                        or c.feedback.enabled
                        or c.stop_event.is_set()
                    ):
                        return "stopped"
                    if time.monotonic_ns() >= deadline:
                        return "expired"
                    try:
                        written = link._sock.send(data)
                    except BlockingIOError:
                        written = None
                    except OSError:
                        return "disconnected"
                    if written is not None:
                        if written != len(data):
                            link.close()
                            return "partial"
                        return (
                            "queued"
                            if time.monotonic_ns() < deadline
                            else "queued_late"
                        )
            time.sleep(0.001)
