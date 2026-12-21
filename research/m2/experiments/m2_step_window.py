"""Bounded, offline-only rt02 timing. Read after both workers have joined.

Control and DISARM have different clocks of execution. Never match by row
position: each stream has its own sequence, source and host monotonic times.
"""

import time
from itertools import pairwise

from m2_host_timing import require
from m2_step_timing import STAGES
from m2_stream_buffer import Rows


class Window:
    def __init__(self, capacity):
        require(type(capacity) is int and capacity > 0, "capacity")
        self.steps = Rows(capacity, "<II11Q")
        self.sends = Rows(capacity, "<III3Q")
        self.pending = [0] * 13
        self.index = 0
        self.request = None
        self.invalid = False

    def mark(self, name, cycle=None, source=None):
        at = time.monotonic_ns()
        if self.index >= len(STAGES) or STAGES[self.index] != name:
            self.invalid = True
            return
        if self.index == 0:
            self.pending[0:2] = cycle, source
        self.pending[3 + self.index] = at
        self.index += 1

    def wrap_step(self, step):
        def run(c):
            self.pending[2] = time.monotonic_ns()
            step(c)
            self.mark("finish")
            if self.index == len(STAGES):
                self.steps.append(self.pending)
            self.index = 0

        return run

    def wrap_dispatch(self, dispatch):
        def run(requested):
            self.request = requested
            try:
                return dispatch(requested)
            finally:
                self.request = None

        return run

    def wrap_send(self, c, send):
        def run(fb, mode, target):
            begin = time.monotonic_ns()
            result = send(fb, mode, target)
            end = time.monotonic_ns()
            if mode != 0 or self.request is None:
                self.invalid = True
            else:
                self.sends.append(
                    (c.seq, fb.seq, fb.sample_us, self.request, begin, end)
                )
            return result

        return run

    def export(self, cycles, packets):
        """packets contains (command, source frame, sample_us, notify_ns)."""
        require(
            not self.invalid and not self.index and self.request is None,
            "incomplete trace",
        )
        steps, sends = self.steps.export(), self.sends.export()
        require(len(steps) == cycles > 0 and len(sends) == len(packets) > 0, "count")
        for row in steps:
            require(list(row[2:]) == sorted(row[2:]), "step order")
        for a, b in pairwise(steps):
            require(a[0] + 1 == b[0] and a[1] <= b[1] and a[-1] <= b[2], "cycle order")
        for row, packet in zip(sends, packets, strict=True):
            require(
                row[:3] == tuple(packet[:3])
                and row[3] <= row[4] <= packet[3] <= row[5],
                "dispatch binding",
            )
        for a, b in pairwise(sends):
            require(
                a[0] + 1 == b[0] and a[1] // 2 < b[1] // 2 and a[-1] <= b[3],
                "send order",
            )
        return {
            "steps": steps,
            "sends": sends,
            "bytes_reserved": len(self.steps.data) + len(self.sends.data),
        }
