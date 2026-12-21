"""Offline rt02 DISARM admission. No recovery or automatic rearming."""

import time

from m2_link_generation import capture


class IdleOrigin:
    def __init__(self, timer, connection, clock=time.monotonic_ns):
        self.timer = timer
        self.connection = connection
        self.clock = clock
        self.generation = timer.c.generation
        self.origin = None
        self.feedback = None
        self.arrival = None

    def eligible(self, origin, arrival):
        return (
            origin is not None
            and capture(self.connection) is origin
            and type(arrival) is int
            and arrival >= 0
            and 0 <= self.clock() - arrival < 75_000_000
        )

    def receive(self, origin, arrival, raw):
        c = self.timer.c
        with c.lock:
            if not self.eligible(origin, arrival):
                return False
            previous = c.feedback
            c.receive(raw)
            if c.feedback is None or c.feedback is previous:
                return False
            self.feedback = c.feedback
            self.origin = origin
            self.arrival = arrival
            return True

    def dispatch(self, requested):
        c = self.timer.c
        with c.lock:
            if (
                c.generation != self.generation
                or c.feedback is not self.feedback
                or not self.eligible(self.origin, self.arrival)
            ):
                return 0
            return self.timer.dispatch(requested)
