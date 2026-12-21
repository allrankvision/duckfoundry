"""Private simulation only. Two stats requests over one inherited Unix stream."""

import os
import socket
import subprocess
import sys
from pathlib import Path

from pip._vendor import msgpack

EXIT = 73
PREFIX = 32


def _read(sock):
    decoder = msgpack.Unpacker(max_buffer_size=131072)
    while True:
        part = sock.recv(65536)
        if not part:
            raise EOFError("observer stream closed")
        decoder.feed(part)
        for value in decoder:
            return value


def check_prefix(raw):
    """Require a successful second response envelope, but no complete result."""
    if type(raw) is not bytes or len(raw) != PREFIX:
        raise ValueError("partial response size")
    decoder = msgpack.Unpacker()
    decoder.feed(raw)
    if decoder.read_array_header() != 4 or [decoder.unpack() for _ in range(3)] != [
        1,
        2,
        None,
    ]:
        raise ValueError("wrong response envelope")
    if decoder.read_map_header() < 3:
        raise ValueError("short response map")
    decoder = msgpack.Unpacker()
    decoder.feed(raw)
    if list(decoder):
        raise ValueError("unexpected complete response")


def child(control, stream, mode):
    stream.settimeout(0.3)
    control.settimeout(8)
    control.sendall(msgpack.packb(os.getpid()))
    for index in (1, 2):
        key = _read(control)
        if not isinstance(key, str) or len(key) > 3840 or (index == 1 and key):
            raise ValueError("unexpected query")
        stream.sendall(msgpack.packb([0, index, "$/serial/stats", ["m2_ack_v2", key]]))
        if index == 2 and mode == "partial":
            raw = stream.recv(PREFIX, socket.MSG_WAITALL)
            check_prefix(raw)
            control.sendall(msgpack.packb(raw))
            os._exit(EXIT)
        kind, number, error, result = _read(stream)
        if (kind, number, error) != (1, index, None):
            raise ValueError("observer response")
        control.sendall(msgpack.packb(result))


class PartialReply(Exception):
    """The child exited after consuming only a response prefix."""


class Observer:
    def __init__(self, stack, path, mode, cleanup):
        self.mode = mode
        self.control, peer = socket.socketpair()
        stack.callback(self.control.close)
        self.control.settimeout(2)
        with peer, socket.socket(socket.AF_UNIX) as conn:
            conn.connect(path)
            self.process = subprocess.Popen(
                [
                    sys.executable,
                    "-I",
                    "-B",
                    str(Path(__file__).resolve()),
                    str(peer.fileno()),
                    str(conn.fileno()),
                    mode,
                ],
                pass_fds=(peer.fileno(), conn.fileno()),
            )
            stack.callback(cleanup, self.process)
        if _read(self.control) != self.process.pid:
            raise ValueError("wrong observer process")
        self.calls = 0
        self.note = {"mode": mode, "pid": self.process.pid, "parent": os.getpid()}

    def call(self, method, name, key, *, timeout):
        if (method, name, timeout) != (
            "$/serial/stats",
            "m2_ack_v2",
            0.2,
        ) or self.calls >= 2:
            raise ValueError("unexpected observer call")
        self.calls += 1
        self.control.sendall(msgpack.packb(key))
        result = _read(self.control)
        if self.calls == 2:
            code = self.process.wait(timeout=2)
            self.note.update(exit=code, requested=key)
            if self.mode == "partial" and code == EXIT:
                check_prefix(result)
                self.note["prefix"] = result.hex()
                raise PartialReply
            if self.mode != "complete" or code:
                raise ValueError("unexpected observer exit")
        return result


if __name__ == "__main__":
    with (
        socket.socket(fileno=int(sys.argv[1])) as ctl,
        socket.socket(fileno=int(sys.argv[2])) as stream,
    ):
        child(ctl, stream, sys.argv[3])
