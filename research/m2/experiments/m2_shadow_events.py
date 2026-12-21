"""Compact, bounded mirror of the archived control loop's rolling event deque."""

import collections
import struct

MAGIC = b"M2E1"
HEAD = struct.Struct("<4sII")
# type, cycle, time, feedback, command, epoch or mode, then numeric payload
HEADER = struct.Struct("<BIQIII")
KINDS = ("tick", "inference", "submit")
PAYLOAD = (struct.Struct("<"), struct.Struct("<104d"), struct.Struct("<15d"))
MAX_STEP = sum(HEADER.size + p.size for p in PAYLOAD)
MODEL = "xgoduck_walk.onnx"


class Events(collections.deque):
    """Controller lock serializes the original append calls. No hot-path I/O."""

    def __init__(self, original, cycles):
        super().__init__(original, maxlen=original.maxlen)
        self.data = bytearray(HEAD.size + MAX_STEP * cycles)
        self.pos = HEAD.size
        self.count = self.ticks = 0
        self.invalid = False

    def append(self, event):
        super().append(event)
        kind = event["kind"]
        if kind not in KINDS or self.invalid:
            return
        i = KINDS.index(kind)
        if self.pos + HEADER.size + PAYLOAD[i].size > len(self.data):
            self.invalid = True
            return
        if i == 0:
            self.ticks += 1
            self.invalid = event["mode"] != "shadow" or event["epoch"] != 0
            payload = ()
        elif i == 1:
            self.invalid = event["model"] != MODEL
            payload = (
                *event["obs"],
                *event["raw_action"],
                *event["filtered_action"],
                *event["policy_targets"],
            )
        else:
            self.invalid = event["command_mode"] != 0 or event["epoch"] != 0
            payload = event["target"]
        HEADER.pack_into(
            self.data,
            self.pos,
            i,
            event["cycle"],
            event["ns"],
            event.get("source_seq", 0),
            event.get("command_seq", 0),
            event.get("command_mode", 0),
        )
        self.pos += HEADER.size
        PAYLOAD[i].pack_into(self.data, self.pos, *payload)
        self.pos += PAYLOAD[i].size
        self.count += 1

    def seal(self, cycles):
        if self.invalid or self.ticks != cycles:
            raise ValueError("incomplete event trace")
        HEAD.pack_into(self.data, 0, MAGIC, self.count, cycles)
        return memoryview(self.data)[: self.pos]


def read(raw):
    magic, n, cycles = HEAD.unpack_from(raw)
    if magic != MAGIC or not 0 < cycles <= n <= 3 * cycles:
        raise ValueError("event header")
    pos = HEAD.size
    prior = -1
    seen = 0
    for _ in range(n):
        i, c, t, seq, cmd, mode = HEADER.unpack_from(raw, pos)
        if i == 0:
            prior = -1
            seen += 1
        if (
            not 0 <= i < 3
            or c != seen
            or i <= prior
            or mode
            or (i != 2 and cmd)
            or bool(i) != bool(seq)
        ):
            raise ValueError("event order")
        prior = i
        pos += HEADER.size
        f = PAYLOAD[i].unpack_from(raw, pos)
        pos += PAYLOAD[i].size
        e = {"kind": KINDS[i], "cycle": c, "ns": t}
        if i == 0:
            e.update(epoch=0, mode="shadow")
        elif i == 1:
            e.update(
                source_seq=seq,
                model=MODEL,
                obs=list(f[:61]),
                raw_action=list(f[61:75]),
                filtered_action=list(f[75:89]),
                policy_targets=list(f[89:]),
            )
        else:
            e.update(
                epoch=0, source_seq=seq, command_seq=cmd, command_mode=0, target=list(f)
            )
        yield e
    if pos != len(raw) or seen != cycles:
        raise ValueError("truncated event trace")
