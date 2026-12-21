"""M2P1 frozen DISARM readback. No retries, cache or scalar fallback."""

import struct

HEADER = struct.Struct("<4s16sIII")
LIMIT = 40
BODY = struct.Struct(f"<{LIMIT}I")
SIZE = HEADER.size + BODY.size


class Pages:
    def __init__(self, tag, call):
        self.tag = tag.bytes
        self.call = call
        self.ordinal = 0

    def __call__(self, offset, length):
        # Each request covers one already bounded part of one block.
        words = []
        for start in range(offset, offset + length, LIMIT):
            count = min(LIMIT, offset + length - start)
            self.ordinal += 1
            request = HEADER.pack(b"M2P1", self.tag, self.ordinal, start, count)
            response = self.call(start, request)
            if type(response) is not bytes or len(response) != SIZE:
                raise ValueError("wrong M2P1 binary response")
            if response[: HEADER.size] != request:
                raise ValueError("unbound or misplaced M2P1 page")
            data = BODY.unpack_from(response, HEADER.size)
            if any(data[count:]):
                raise ValueError("nonzero M2P1 padding")
            words.extend(data[:count])
        return words
