"""Inspect one DQR3 dump offline. A valid checksum establishes neither
a fresh reply, a physical fault nor the identity of the sender.
"""

import argparse
import json
import struct
import zlib
from pathlib import Path

HEADER = struct.Struct("<4s7I")
SLOT = struct.Struct("<3I4B16s")
CRC = struct.Struct("<I")
SIZE = HEADER.size + 4 * SLOT.size + CRC.size
SITES = {
    1: "state",
    2: "drain",
    4: "before_goal",
    8: "prepare",
    16: "restore",
    32: "other",
}
COUNTS = (
    "flagged",
    "long_bit1",
    "short_bit1",
    "outside_bit1",
    "bad_checksum",
    "interrupted",
)
LIMIT = 0xFFFFFFFF


def _record(entry, index):
    start, end, read_us, n, first, last, sites, buf = SLOT.unpack(entry)
    if (
        first not in SITES
        or last not in SITES
        or sites & ~63
        or not sites & first
        or not sites & last
    ):
        raise ValueError("invalid read site")
    if n not in (6, 16) or any(buf[n:]):
        raise ValueError("invalid width or padding")
    raw = buf[:n]
    if (
        raw[:2] != b"\xff\xff"
        or raw[2] >= 254
        or raw[3] != n - 4
        or sum(raw[2:]) % 256 != 255
    ):
        raise ValueError("invalid inner packet")
    header = raw[4]
    tail = raw[14] if n == 16 else None
    bit = bool((header | (tail or 0)) & 2)
    outside = sites != 1 or start != end
    if not (header or tail) or (index > 0 and not bit):
        raise ValueError("wrong alarm bits")
    if (
        (index == 1 and n != 16)
        or (index == 2 and n != 6)
        or (index == 3 and not outside)
    ):
        raise ValueError("wrong first-event slot")
    return {
        "start_seq": start,
        "end_seq": end,
        "observed_us": read_us,
        "length": n,
        "read_sites": [name for flag, name in SITES.items() if flag & sites],
        "first_site": SITES[first],
        "last_site": SITES[last],
        "same_state_window": not outside,
        "address": raw[2],
        "header": header,
        "last_data_byte": tail,
        "header_bit1": bool(header & 2),
        "last_byte_bit1": None if tail is None else bool(tail & 2),
        "both_in_this_packet": None if tail is None else bool(header & tail & 2),
        "bit1": bit,
        "request_attributed": False,
    }


def review(packet):
    """Counters overlap. Never add the outside counter to the two lengths."""
    if not isinstance(packet, (bytes, bytearray)) or len(packet) != SIZE:
        raise ValueError("expected one DQR3 binary dump")
    packet = bytes(packet)
    if CRC.unpack_from(packet, SIZE - 4)[0] != zlib.crc32(packet[:-4]):
        raise ValueError("outer CRC mismatch")
    magic, seq, total, long, short, outside, bad, interrupted = HEADER.unpack_from(
        packet
    )
    if magic != b"DQR3":
        raise ValueError("unknown format")
    bit1 = min(LIMIT, long + short)
    if not outside <= bit1 <= total:
        raise ValueError("inconsistent counters")
    counts = dict(
        zip(COUNTS, (total, long, short, outside, bad, interrupted), strict=True)
    )
    events = {}
    raw = {}
    for i, name in enumerate(COUNTS[:4]):
        off = HEADER.size + SLOT.size * i
        slot = packet[off : off + SLOT.size]
        if not counts[name]:
            if any(slot):
                raise ValueError("event in empty slot")
            continue
        raw[name] = slot
        events[name] = _record(slot, i)
    for name, event in events.items():
        if not event["bit1"]:
            if total == bit1 and total < LIMIT:
                raise ValueError("unaccounted flagged event")
            continue
        kind = "long_bit1" if event["length"] == 16 else "short_bit1"
        if not counts[kind] or (
            (name == "flagged" or counts[kind] == 1) and raw[kind] != raw[name]
        ):
            raise ValueError("inconsistent length witness")
        if not event["same_state_window"]:
            if not outside or (
                (name == "flagged" or outside == 1) and raw["outside_bit1"] != raw[name]
            ):
                raise ValueError("inconsistent outside witness")
        elif outside == bit1 and bit1 < LIMIT:
            raise ValueError("missing in-window count")
    return {
        "sample_seq": seq,
        "counts": counts,
        "first": events,
        "saturated": any(n == LIMIT for n in counts.values()),
        "bit1_packets_at_least": bit1,
        "root_cause": None,
        "hardware_clearance": False,
        "real_acceptance": False,
    }


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("dump", type=Path)
    print(json.dumps(review(cli.parse_args().dump.read_bytes()), indent=2))
