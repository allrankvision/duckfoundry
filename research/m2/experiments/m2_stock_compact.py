"""Offline shadow-only experiment. Single producer under the controller lock."""

import struct
import time

from m2_host_timing import change, require

ROW = struct.Struct("<IIIQQQB")


class Journal:
    """Preallocated, no I/O or wraparound. Inspect after producer exits only."""

    def __init__(self, capacity, ns=time.monotonic_ns):
        require(type(capacity) is int and 0 < capacity <= 65536, "capacity")
        self.data = bytearray(ROW.size * capacity)
        self.ns = ns
        self.count = self.lost = 0

    def append(self, cmd, fb, start, begin, end, returned):
        offset = self.count * ROW.size
        if offset >= len(self.data):
            self.lost += 1
            return
        ROW.pack_into(
            self.data, offset, cmd, fb.seq, fb.sample_us, start, begin, end, returned
        )
        self.count += 1

    def records(self):
        require(not self.lost, "journal overflow")
        return list(ROW.iter_unpack(memoryview(self.data)[: self.count * ROW.size]))


def instrument(body, *, inline=False):
    """Keep encoding and notify under the same lock. Exclude packing from end."""
    site = "        self.bridge.notify('duck_command', encode_command(self.seq, fb.sample_us, command_mode, target))"
    guard = """        if command_mode != 0 or self.mode != 'shadow':
            raise RuntimeError('shadow DISARM only')"""
    bound = inline and "self._m2_fence.notify_periodic(" in body
    if inline:
        # Inside the stop fence, before assigning a sequence number.
        increment = "        self.seq = (self.seq+1)&0xffffffff"
        if bound:
            increment = "        number = (self.seq+1)&0xffffffff"
            site = """        packet = encode_command(number, fb.sample_us, command_mode, target)
        self._m2_fence.notify_periodic(self, number, packet)"""
        site = increment + "\n" + site
        guard += (
            """
        observer = getattr(self, '_m2_compact', None)
        if (observer is None or not observer.tag or not self.lock._is_owned()):
            raise RuntimeError('unbound shadow journal')
        journal = observer.log
"""
            + increment
        )
    record = """
        start=journal.ns()
        packet=encode_command(self.seq, fb.sample_us, command_mode, target)
        begin=journal.ns()
        try:
            self.bridge.notify('duck_command',packet)
        except BaseException:
            journal.append(self.seq,fb,start,begin,journal.ns(),False)
            raise
        journal.append(self.seq,fb,start,begin,journal.ns(),True)"""
    if bound:
        record = record.replace("self.seq", "number").replace(
            "self.bridge.notify('duck_command',packet)",
            "self._m2_fence.notify_periodic(self, number, packet)",
        )
    return change(body, site, guard + record)


def correlate(records, words, *, session):
    """Within one supplied offline trial only. No shared boot ID or clock."""
    from m2_consume_reader import decode
    from m2_window_reader import MASK, elapsed

    records = list(records)
    board = decode(words)
    require(board["session"] == session, "session mismatch")
    host = {}
    previous = None
    for index, row in enumerate(records):
        cmd, src, sample, start, begin, end, ok = row
        require(
            all(type(x) is int and 0 <= x <= MASK for x in row[:3])
            and all(type(x) is int for x in row[3:])
            and 0 <= start <= begin <= end < 2**64
            and ok in (0, 1),
            "invalid record",
        )
        if previous:
            require(
                (cmd - previous[0]) & MASK == 1 and previous[5] <= start,
                "dispatch order",
            )
            require(
                bool(elapsed(previous[1], src)) == bool(elapsed(previous[2], sample)),
                "source identity",
            )
        require(cmd not in host, "duplicate dispatch")
        host[cmd] = (index, row)
        previous = row
    require(host, "empty journal")
    results = []
    last = -1
    for w in board["writes"]:
        match = host.pop(w.seq, None)
        require(match is not None and match[1][2] == w.source_us, "unmatched write")
        index, row = match
        require(index > last, "write order differs from dispatch")
        last = index
        take = board["chosen"].get(w.event)
        rx_age = elapsed(w.source_us, w.rx_us)
        adopted = elapsed(w.source_us, take.adopted_us) if take else None
        if take:
            require(rx_age <= adopted, "ambiguous age")
        results.append(
            {
                "command": w.seq,
                "source": row[1],
                "returned": bool(row[6]),
                "encode_ns": row[4] - row[3],
                "notify_ns": row[5] - row[4],
                "rx_age_us": rx_age,
                "overwritten": take is None,
                "tick": take.tick if take else None,
                "slot_us": elapsed(w.rx_us, take.take_us) if take else None,
                "adopt_age_us": adopted,
                "expiry": (
                    "at_write"
                    if rx_age >= 75000
                    else None
                    if not take
                    else "by_adoption"
                    if adopted >= 75000
                    else "fresh"
                ),
            }
        )
    # Edges are relative to observed matches, not proof of non-delivery.
    gaps = {"leading": [], "interior": [], "trailing": [], "no_anchor": []}
    first = results[0]["command"] if results else None
    left = next((i for i, r in enumerate(records) if r[0] == first), None)
    for cmd, (index, _) in host.items():
        location = (
            "no_anchor"
            if left is None
            else "leading"
            if index < left
            else "trailing"
            if index > last
            else "interior"
        )
        gaps[location].append(cmd)
    # Unwrap successive source stamps forward from the last known write.
    # No cross-clock subtraction. A source after the final take could not
    # have reached that take. Earlier sources need not have been sent yet.
    after = []
    if last >= 0:
        final = elapsed(records[last][2], board["takes"][-1].take_us)
        span = 0
        for i in range(last + 1, len(records)):
            span += elapsed(records[i - 1][2], records[i][2])
            if span > final:
                after.append(records[i][0])
    return {
        "source_after_window": after,
        "unmatched_position": gaps,
        "matched": results,
        "unclassified": list(host),
        "failed_calls": [r[0] for r in records if not r[6]],
        "eligible_for_acceptance": False,
    }
