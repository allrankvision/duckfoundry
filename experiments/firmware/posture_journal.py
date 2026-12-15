"""Bounded reference journal for passive, post-trial diagnostics.

The controller owns the lock. Published event objects are immutable by
convention. Never put mutable controller state, HTTP, or disk I/O in append.
Logical positions count records even across MCU resets and clock wraps.
"""

PAGE_SIZE = 128
CAPACITY = 65_536


class PostureJournal:
    def __init__(self, capacity=CAPACITY):
        if type(capacity) is not int or capacity < PAGE_SIZE:
            raise ValueError("Journal needs at least one page")
        self._slots = [None] * capacity
        self.end = 0
        self.starts = 0

    def append(self, event):
        index = self.end
        self._slots[index % len(self._slots)] = (index, event)
        self.end += 1
        if event["kind"] == "posture_start":
            self.starts += 1

    @property
    def floor(self):
        return max(0, self.end - len(self._slots))

    def cursor(self, session, epoch, seq, bad_frames, *, enabled):
        if enabled is not False:
            raise ValueError("No torque-off observation")
        return {
            "schema": 1,
            "session": session,
            "epoch": epoch,
            "seq": seq,
            "floor": self.floor,
            "end": self.end,
            "starts": self.starts,
            "bad_frames": bad_frames,
            "torque_off": True,
        }

    def page(self, session, start, stop):
        if (
            type(start) is not int
            or type(stop) is not int
            or not self.floor <= start < stop <= self.end
        ):
            raise ValueError("Missing or expired journal range")
        limit = min(stop, start + PAGE_SIZE)
        return {
            "schema": 1,
            "session": session,
            "start": start,
            "stop": stop,
            "events": [self._slots[i % len(self._slots)] for i in range(start, limit)],
        }
