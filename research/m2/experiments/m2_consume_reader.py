"""Decode and correlate the fixed 64-tick M2C1 DISARM trace, offline only."""

import itertools
from typing import NamedTuple

if __package__:
    from . import m2_host_timing as host
    from .m2_window_reader import (
        MASK,
        checked,
        elapsed,
        read_twice,
        require,
        scalar_span,
    )
else:
    import m2_host_timing as host
    from m2_window_reader import (
        MASK,
        checked,
        elapsed,
        read_twice,
        require,
        scalar_span,
    )

OFFSET, HEADER = 2013, 10
SIGNATURE = [0x4D324331, 64, 8, 64, 11]


class Write(NamedTuple):
    event: int
    seq: int
    source_us: int
    entry_us: int
    wait_us: int
    rx_us: int
    session: int
    reconnects: int


class Take(NamedTuple):
    event: int
    tick: int
    start_us: int
    wait_us: int
    take_us: int
    batch: int
    selected: int
    accepted: int
    adopted_us: int
    flags: int
    session: int


def length(header):
    require(len(header) == HEADER and header[:5] == SIGNATURE, "M2C1 header")
    w, t, lost, first, last = header[5:]
    require(
        w <= 64 and t == 64 and not lost and not first and last == w + t,
        "incomplete M2C1",
    )
    return HEADER + 8 * w + 11 * t


def decode(words):
    values = checked(words)
    require(len(values) == length(values[:HEADER]), "M2C1 length")
    boundary = HEADER + 8 * values[5]
    writes = [Write(*values[i : i + 8]) for i in range(HEADER, boundary, 8)]
    takes = [Take(*values[i : i + 11]) for i in range(boundary, len(values), 11)]
    sid = takes[0].session
    require(
        sid != MASK and all(row.session == sid for row in writes + takes),
        "invalid or mixed M2C1 sessions",
    )
    require(len({w.reconnects for w in writes}) <= 1, "reconnect during M2C1")
    require(
        all(a.event < b.event for a, b in itertools.pairwise(writes)),
        "write order",
    )
    for index, t in enumerate(takes):
        require(t.tick == 3000 + index and t.flags <= 31, "tick or flags")
        if index:
            prev = takes[index - 1]
            require(prev.event < t.event, "take order")
            elapsed(prev.adopted_us if prev.batch else prev.take_us, t.start_us)
    pending = []
    previous = None
    chosen = {}
    overwritten = []
    for ordinal, r in enumerate(sorted(writes + takes, key=lambda r: r.event), 1):
        require(r.event == ordinal, "missing lock event")
        writing = isinstance(r, Write)
        stamp = r.rx_us if writing else r.take_us
        if previous is not None:
            elapsed(previous, stamp)
        previous = stamp
        elapsed(r.entry_us if writing else r.start_us, r.wait_us)
        elapsed(r.wait_us, stamp)
        if writing:
            pending.append(r)
            continue
        require(r.batch == len(pending), "batch mismatch")
        # These archived paths only accept valid DISARM. An expired source
        # can keep the IMU latch set even when acceptedSeq was updated.
        expected_latch = bool(r.flags & 8)
        if pending:
            latest = pending[-1]
            require(
                (r.flags & 3) == 3
                and r.selected == latest.event
                and r.accepted == latest.seq,
                "wrong command",
            )
            elapsed(stamp, r.adopted_us)
            if r.flags & 4 and (r.start_us - latest.source_us) & MASK <= 150000:
                expected_latch = False
            chosen[latest.event] = r
            overwritten.extend(pending[:-1])
            pending.clear()
        else:
            require(
                not (r.flags & 3 or r.selected or r.accepted or r.adopted_us),
                "nonempty idle tick",
            )
        require(bool(r.flags & 16) == expected_latch, "IMU latch mismatch")
    require(not pending, "unconsumed suffix")
    return {
        "session": sid,
        "writes": writes,
        "takes": takes,
        "chosen": chosen,
        "overwritten": overwritten,
    }


def read_frozen(read, window_session=None):
    return read_spans(scalar_span(read), window_session)


def read_spans(span, window_session):
    words = read_twice(span, OFFSET, HEADER, length, "M2C1")
    result = decode(words)
    require(
        window_session in (None, result["session"]), "different M2W1 and M2C1 sessions"
    )
    return {"words": words, "decoded": result}


def correlate(host_data, words):
    """Match command numbers AND MCU sample stamps, in one supplied trial.

    No shared boot identity is encoded. The caller must bind both files to
    the same trial. A host send outside the observed callbacks is unclassified.
    Never subtract timestamps from different machines.
    """
    host_rows = host.decode(host_data)
    mcu = decode(words)
    sent = [r for r in host_rows if r.outcome == host.SENT]
    by_key = {(r.command, r.sample_us): r for r in sent}
    require(len(by_key) == len(sent), "ambiguous dispatch")
    # A sample is produced after its tick's command lock. Check every
    # callback, including replaced writes, against its own source tick.
    # Event order breaks ties at equal microsecond timestamps.
    ticks = {t.tick: t for t in mcu["takes"]}
    result = []
    for w in mcu["writes"]:
        r = by_key.pop((w.seq, w.source_us), None)
        require(r is not None, "missing dispatch or wrong sample")
        source = ticks.get(r.source)
        following = ticks.get(r.source + 1)
        require(
            r.source < mcu["takes"][-1].tick
            and (source is None or (
                source.event < w.event
                and (w.source_us - source.take_us) & MASK < 2**31
            ))
            and (following is None or
                 (following.start_us - w.source_us) & MASK < 2**31)
            and (w.entry_us - w.source_us) & MASK < 2**31,
            "M2C1 source chronology",
        )
        take = mcu["chosen"].get(w.event)
        result.append(
            {
                "command": w.seq,
                "source": r.source,
                "host_order": r.ordinal,
                "decision_age_ns": r.point - r.rx_ns,
                "host_lock_ns": r.acquired - r.attempt,
                "mcu_order": w.event,
                "mcu_rx_age_us": elapsed(w.source_us, w.rx_us),
                "tick": take.tick if take else None,
                "write_to_take_us": elapsed(w.rx_us, take.take_us) if take else None,
                "adopt_age_us": elapsed(w.source_us, take.adopted_us) if take else None,
                "overwritten": take is None,
            }
        )
    # Matching keys can recur after reboot. Raw files never establish a
    # shared boot or successful frozen acquisition, even with a perfect join.
    return {
        "matched": result,
        "unclassified": [r.command for r in by_key.values()],
        "eligible_for_acceptance": False,
    }
