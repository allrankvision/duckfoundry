"""Request short retrospective windows without blocking a dispatch thread."""

import os
import struct
import uuid

FILES = ("pace.gaps", "peer.gaps")
THRESHOLD = 20_000_000
LIMIT = 128
DEPTH = 512


class Watch:
    def __init__(self, stack, folder):
        self.tag = uuid.uuid4().hex
        self.folder = folder
        self.writer = []
        self.reader = {}
        self.last = self.time = self.count = self.lost = 0
        for side in ("peer", "pace"):
            rd, wr = os.pipe()
            stack.callback(os.close, rd)
            stack.callback(os.close, wr)
            os.set_blocking(wr, False)
            self.reader[side] = rd
            self.writer.append(wr)

    def args(self, side):
        return [
            "--gap-trace",
            str(self.reader[side]),
            self.folder / (side + ".gaps"),
            self.tag,
        ]

    def __call__(self, seq, stamp):
        # A fixed positive control exercises both readers in a quiet run.
        if self.last and (
            seq == 3008 or seq != self.last + 1 or stamp - self.time >= THRESHOLD
        ):
            self.count += 1
            key = struct.pack("=I", seq)
            for fd in self.writer:
                try:
                    if os.write(fd, key) != len(key):
                        self.lost += 1
                except OSError:
                    self.lost += 1
        self.last, self.time = seq, stamp

    def report(self):
        return {"tag": self.tag, "hits": self.count, "lost": self.lost}
