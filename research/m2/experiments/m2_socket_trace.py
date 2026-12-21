"""Observe successful local socket writes on a disposable Bridge 0.5.0 only."""

import json
import struct
import time


class Writes:
    def __init__(self, sock):
        self.sock = sock
        self.rows = []

    def __getattr__(self, name):
        return getattr(self.sock, name)

    def send(self, view, *args):
        start = time.monotonic_ns()
        n = self.sock.send(view, *args)
        end = time.monotonic_ns()
        # Bridge serializes writers through the whole send_all loop.
        self.rows.append((start, end, len(view), bytes(view[:n]).hex()))
        return n


def check(condition):
    if not condition:
        raise ValueError("invalid socket trace")


def decode(raw, sent, stop):
    from pip._vendor import msgpack

    rows = json.loads(raw)
    check(type(rows) is list)
    last = remaining = 0
    buf = bytearray()
    commands = {}
    for start, end, size, text in rows:
        check(all(type(x) is int for x in (start, end, size)))
        check(last <= start <= end and (not remaining or size == remaining))
        chunk = bytes.fromhex(text)
        check(0 < len(chunk) <= size)
        if not remaining:
            first = start
        last = end
        remaining = size - len(chunk)
        buf.extend(chunk)
        if remaining:
            continue
        packet = msgpack.unpackb(bytes(buf), raw=False)
        buf.clear()
        check(type(packet) is list and len(packet) >= 3)
        if packet[:2] != [2, "duck_command"]:
            continue
        check(len(packet) == 3 and len(packet[2]) == 1)
        frame = packet[2][0]
        check(type(frame) is bytes and len(frame) == 80)
        magic, cmd, sample, ttl, mode, flags, reserved = struct.unpack_from(
            "<4sIIIBBH", frame
        )
        check(magic == b"DQC1" and not (ttl or mode or flags or reserved))
        check(cmd not in commands)
        commands[cmd] = (sample, first, start, end)
    check(not remaining)
    sent = list(sent)
    check(list(commands) == [r.command for r in sent] + [stop.command])
    sample, first, start, end = commands[stop.command]
    check(sample == 0 and stop.begin <= first <= start <= end <= stop.end)
    for r in sent:
        sample, first, start, end = commands[r.command]
        check(sample == r.sample_us and r.begin <= first <= start <= end <= r.end)
    return commands
