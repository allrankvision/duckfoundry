"""Offline only. Single-flight trace exchange on a prestarted local socket pair.

No HTTP, hardware, automatic restart or fallback encoder. A failed exchange
retires its channel so a late reply can never satisfy another request.
"""

import hashlib
import resource
import socket
import struct
import subprocess
import sys
import threading
import time
from pathlib import Path

import m2_live_export as live
from m2_trace_snapshot import snapshot

REQUEST = struct.Struct("!II")
REPLY = struct.Struct("!IIQQ32s")
MAX_BODY = 16 * 1024 * 1024
TIMEOUT_NS = 250_000_000
FAULT_AT = 5
CASES = ("idle", "normal", "blocked", "eof", "slow", "cancel")
clock = time.monotonic_ns


class Refused(Exception):
    """No body is usable."""


def rss():
    peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    return peak if sys.platform == "darwin" else 1024 * peak


def remaining(deadline):
    ns = deadline - clock()
    if ns <= 0:
        raise TimeoutError
    return ns / 1e9


def receive(sock, size, deadline):
    buf = bytearray(size)
    view = memoryview(buf)
    while view:
        sock.settimeout(remaining(deadline))
        count = sock.recv_into(view)
        if not count:
            raise EOFError
        view = view[count:]
    remaining(deadline)
    return buf


def child(fd, case):
    try:
        serve(fd, case)
    except (BrokenPipeError, ConnectionResetError):
        # The reader retires the channel on a timeout or cancellation.
        return


def serve(fd, case):
    with socket.socket(fileno=fd) as sock, sock.makefile("rb") as reader:
        sock.sendall(struct.pack("!Q", rss()))
        while header := reader.read(REQUEST.size):
            number, size = REQUEST.unpack(header)
            if not 0 < size <= live.MAX:
                return
            fault = case if number == FAULT_AT else "normal"
            if fault in ("blocked", "cancel"):
                time.sleep(3)
                return
            start = time.process_time_ns()
            raw = reader.read(size)
            if len(raw) != size:
                return
            body = live.compact(live.restore(raw))
            if not 0 < len(body) <= MAX_BODY:
                return
            sha = hashlib.sha256(body).digest()
            sock.sendall(
                REPLY.pack(
                    number, len(body), rss(), time.process_time_ns() - start, sha
                )
            )
            if fault == "eof":
                sock.sendall(body[:1024])
                return
            if fault == "slow":
                for offset in range(0, len(body), 1024):
                    sock.sendall(body[offset : offset + 1024])
                    time.sleep(0.025)
            else:
                sock.sendall(body)
            del raw, body


def stable(owner):
    if (
        owner.mode != "shadow"
        or owner.arm_pending is not False
        or owner.stop_event.is_set()
        or owner.feedback is None
        or owner.feedback.enabled is not False
    ):
        raise Refused("state")
    return owner.generation, owner.trace_session, owner.trace_epoch


class Channel:
    def __init__(self, case):
        if case not in CASES:
            raise ValueError("case")
        self.lock = threading.Lock()
        self.retired = threading.Event()
        self.number = 0
        self.sock, other = socket.socketpair()
        self.sock.setsockopt(socket.SOL_SOCKET, socket.SO_SNDBUF, 65536)
        self.proc = None
        try:
            with other:
                code = "import sys;sys.path.insert(0,sys.argv[1]);from m2_bounded_export import child;child(int(sys.argv[2]),sys.argv[3])"
                self.proc = subprocess.Popen(
                    [
                        sys.executable,
                        "-I",
                        "-B",
                        "-c",
                        code,
                        str(Path(__file__).resolve().parent),
                        str(other.fileno()),
                        case,
                    ],
                    pass_fds=(other.fileno(),),
                    stdin=subprocess.DEVNULL,
                )
            (self.start_rss,) = struct.unpack(
                "!Q", receive(self.sock, 8, clock() + 4_000_000_000)
            )
        except BaseException:
            self.close()
            raise

    def cancel(self):
        self.retired.set()
        try:
            self.sock.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass
        # On macOS shutdown alone can leave the peer blocked with unread data.
        self.sock.close()

    def close(self):
        # Called by harness teardown only. The control loop never joins.
        self.cancel()
        if self.proc is not None:
            try:
                self.proc.wait(0.1)
            except subprocess.TimeoutExpired:
                self.proc.kill()
                self.proc.wait(1)

    def exchange(self, owner, marks):
        if not self.lock.acquire(False):
            raise Refused("busy")
        try:
            if self.retired.is_set():
                raise Refused("retired")
            deadline = clock() + TIMEOUT_NS
            if not owner.lock.acquire(False):
                raise Refused("contended")
            try:
                marks["locked"] = clock()
                key = stable(owner)
                rows = snapshot(owner.trace_events)
                marks["copied"] = clock()
            finally:
                owner.lock.release()
            if len(rows) != live.CAPACITY or not all(type(x) is bytes for x in rows):
                raise Refused("layout")
            payload = b"".join(rows)
            if len(payload) > live.MAX:
                raise Refused("oversize")
            self.number += 1
            marks["number"] = self.number
            marks["input_bytes"] = len(payload)
            try:
                self.sock.settimeout(remaining(deadline))
                self.sock.sendall(REQUEST.pack(self.number, len(payload)))
                self.sock.settimeout(remaining(deadline))
                self.sock.sendall(payload)
                marks["sent"] = clock()
                number, size, peak, cost, sha = REPLY.unpack(
                    receive(self.sock, REPLY.size, deadline)
                )
                marks["header"] = clock()
                if number != self.number or not 0 < size <= MAX_BODY:
                    raise Refused("header")
                body = receive(self.sock, size, deadline)
                if hashlib.sha256(body).digest() != sha:
                    raise Refused("digest")
                marks.update(peak=peak, child_cpu=cost)
                remaining(deadline)
            except (OSError, EOFError, Refused) as exc:
                stopped = self.retired.is_set()
                self.cancel()
                if isinstance(exc, Refused):
                    raise
                reason = (
                    "cancelled"
                    if stopped
                    else "timeout"
                    if isinstance(exc, TimeoutError)
                    else "closed"
                )
                raise Refused(reason) from exc
            if not owner.lock.acquire(False):
                raise Refused("changed")
            try:
                if key != stable(owner):
                    raise Refused("changed")
            finally:
                owner.lock.release()
            if self.retired.is_set():
                raise Refused("cancelled")
            if clock() >= deadline:
                self.cancel()
                raise Refused("timeout")
            return body, rows
        finally:
            self.lock.release()
