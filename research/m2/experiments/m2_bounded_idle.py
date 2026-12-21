"""Offline Unix socketpair experiment. Never installed on an app connection."""

import select
import socket
import struct
import threading
import time

from m2_stop_fence import StopFence


class BoundedIdle:
    """One local ordinary DISARM and one terminal DISARM, no reconnect or retry."""

    def __init__(self, transport, protocol, signal):
        self.link = transport
        self.sock = transport._sock
        if self.sock.family != socket.AF_UNIX or self.sock.getpeername():
            raise ValueError("anonymous Unix pair only")
        if self.sock.getblocking():
            raise ValueError("requires dedicated nonblocking socket")
        self.fence = StopFence(signal)
        self.protocol = protocol
        self.once = threading.Lock()
        self.ordinary = None
        self.terminal = None

    @staticmethod
    def command(seq, source):
        return struct.pack(
            "<4sIIIBBH15f", b"DQC1", seq, source, 0, 0, 0, 0, *([0.0] * 15)
        )

    def _write(self, data, deadline, terminal):
        lock = self.link._send_lock
        while True:
            if not terminal and self.fence.signal.is_set():
                return "cancelled"
            left = deadline - time.monotonic_ns()
            if left <= 0:
                return "lock_timeout"
            if lock.acquire(timeout=min(left / 1e9, 0.002)):
                break
        try:
            while True:
                if not terminal and self.fence.signal.is_set():
                    return "cancelled"
                left = deadline - time.monotonic_ns()
                if left <= 0:
                    return "write_timeout"
                try:
                    n = self.sock.send(data, socket.MSG_DONTWAIT)
                except BlockingIOError:
                    select.select([], [self.sock], [], min(left / 1e9, 0.002))
                    continue
                if n != len(data):
                    # A truncated message invalidates the entire stream.
                    self.link.close()
                    return "partial"
                return "queued" if time.monotonic_ns() < deadline else "queued_late"
        except OSError:
            self.link.close()
            return "disconnected"
        finally:
            lock.release()

    def send(self, received_ns):
        def admitted():
            if (
                type(received_ns) is not int
                or received_ns < 0
                or received_ns > time.monotonic_ns()
            ):
                raise ValueError("future sample")
            if not self.once.acquire(False):
                raise ValueError("single sample only")
            self.ordinary = "started"
            data = self.protocol.pack_notification(
                "duck_command", (self.command(1, 10000),)
            )
            self.ordinary = self._write(data, received_ns + 75000000, False)
            return self.ordinary

        return self.fence.send(admitted)

    def stop(self):
        deadline = time.monotonic_ns() + 75000000

        def terminal():
            data = self.protocol.pack_notification(
                "duck_command", (self.command(2, 0),)
            )
            self.terminal = self._write(data, deadline, True)
            if self.terminal != "queued":
                raise TimeoutError(self.terminal)

        self.fence.stop(terminal)
