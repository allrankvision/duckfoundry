"""Bound the offline recorder's object graph while the measured threads run.

One writer per table. Bridge submission and worker entry share a queue slot,
but write disjoint fields. Decode only after the producers have stopped.
"""

import struct


class Rows:
    def __init__(self, capacity, layout, names=()):
        self.row = struct.Struct(layout)
        self.names = tuple(names)
        self.index = {name: i for i, name in enumerate(self.names)}
        self.count = 0
        self.data = bytearray(self.row.size * capacity)
        self.lost = 0

    def __len__(self):
        return self.count

    def append(self, values):
        at = self.count * self.row.size
        if at >= len(self.data):
            self.lost += 1
            return
        if self.names:
            first, name, *rest = values
            self.row.pack_into(self.data, at, first, self.index[name], *rest)
        else:
            self.row.pack_into(self.data, at, *values)
        self.count += 1

    def export(self):
        if self.lost:
            raise ValueError("incomplete packed rows")
        values = self.row.iter_unpack(
            memoryview(self.data)[: self.count * self.row.size]
        )
        if self.names:
            return [(n, self.names[tag], *rest) for n, tag, *rest in values]
        return list(values)


class Submissions:
    # Do not assume that submit() returns before the callback starts.
    row = struct.Struct("<IIQQB")
    prefix = struct.Struct("<IIQ")
    stamp = struct.Struct("<Q")

    def __init__(self, method, capacity):
        self.method = method
        self.data = bytearray(capacity * self.row.size)
        self.count = 0
        self.lost = 0

    def reserve(self, seq, sample, submitted):
        at = self.row.size * self.count
        if at >= len(self.data):
            self.lost += 1
            return None
        self.prefix.pack_into(self.data, at, seq, sample, submitted)
        self.count += 1
        return at

    def start(self, at, started):
        if at is not None:
            pos = at + self.prefix.size
            if self.stamp.unpack_from(self.data, pos)[0]:
                self.lost += 1
                return
            self.stamp.pack_into(self.data, pos, started)

    def complete(self, at, accepted):
        if at is not None:
            self.data[at + self.row.size - 1] = 1 if accepted is True else 2

    def export(self):
        if self.lost:
            raise ValueError("incomplete submission records")
        out = []
        raw = memoryview(self.data)[: self.count * self.row.size]
        for seq, sample, submitted, started, status in self.row.iter_unpack(raw):
            if not (status == 1 and 0 < submitted <= started):
                raise ValueError("missing or rejected callback")
            out.append([self.method, seq, sample, submitted, started, True])
        return out


def export(rows):
    return rows.export() if isinstance(rows, (Rows, Submissions)) else rows
