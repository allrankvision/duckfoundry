"""Offline helpers for a single local Bridge stream. No device or I/O."""

from collections import deque

TTL = 75_000_000


class Spans:
    """Map unpacker end offsets to the read(s) carrying each complete message."""

    def __init__(self):
        self.blocks = deque()
        self.end = self.consumed = self.last = 0

    def append(self, size, stamp):
        if (
            type(size) is not int
            or size <= 0
            or type(stamp) is not int
            or stamp < self.last
        ):
            raise ValueError("invalid read span")
        self.last = stamp
        self.end += size
        self.blocks.append((self.end, stamp))

    def consume(self, stop):
        if type(stop) is not int or not self.consumed < stop <= self.end:
            raise ValueError("invalid unpacker offset")
        self.consumed = stop
        first = self.blocks[0][1]
        while self.blocks[0][0] < stop:
            self.blocks.popleft()
        end, last = self.blocks[0]
        if stop == end:
            self.blocks.popleft()
        return first, last


class History:
    """One uninterrupted boot, monotone samples only. Never advance the read stamp.

    Assume at most 1.05 host ns per nominal MCU ns, pad both read stamps
    by 4 us and the sample interval by 1 us. This can show excess delay,
    never certify freshness. All arithmetic is in host ns except sample_us.
    """

    def __init__(self):
        self.recent = deque(maxlen=64)

    def observe(self, sample_us, first):
        q = self.recent
        if (
            type(first) is not int
            or first <= 0
            or type(sample_us) is not int
            or not 0 <= sample_us < 2**32
            or (q and (sample_us <= q[-1][0] or first < q[-1][1]))
        ):
            raise ValueError("discontinuity")
        while q and sample_us - q[0][0] > 500000:
            q.popleft()
        stamp = min([first] + [h + 8000 + 1050 * (sample_us - m + 1) for m, h in q])
        q.append((sample_us, first))
        return stamp


def admissible(now, stamp):
    return type(stamp) is int and type(now) is int and 0 < stamp <= now < stamp + TTL
