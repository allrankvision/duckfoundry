"""Read a frozen, single-session M2I1 tail or first-incident window."""

from itertools import pairwise
from typing import NamedTuple

if __package__:
    from . import m2_host_timing as host
    from .m2_window_reader import MASK, checked, elapsed, read_twice, require
else:
    import m2_host_timing as host
    from m2_window_reader import MASK, checked, elapsed, read_twice, require

OFFSET, HEADER, WIDTH, CAPACITY, AFTER = 3253, 8, 18, 40, 12
END = OFFSET + HEADER + WIDTH * CAPACITY
MAGIC, START, LIMIT = 0x4D324931, 3000, 75000
REJECTED, REPLACED, OLD, INCOMING, GAP, SOURCE_ORDER = 1, 2, 4, 8, 16, 32


class Tick(NamedTuple):
    seq: int
    start: int
    take: int
    off_begin: int
    off_end: int
    sample: int
    check: int
    batch: int
    command: int
    source: int
    rx: int
    prior: int
    prior_source: int
    prior_check: int
    flags: int
    session: int
    reconnects: int
    rejected: int


def length(header):
    require(
        len(header) == HEADER and header[:3] == [MAGIC, CAPACITY, WIDTH],
        "M2I1 header",
    )
    count, trigger, cause, last, final = header[3:]
    require(
        START <= last <= final
        and count == min(CAPACITY, last - START + 1)
        and (
            (not trigger and not cause and last == final)
            or (
                START <= trigger <= last
                and cause
                and last == min(trigger + AFTER, final)
            )
        ),
        "incomplete M2I1",
    )
    return HEADER + count * WIDTH


def reason(r):
    seen, got = r.flags & 1, r.flags & 2
    bits = REJECTED if r.rejected else 0
    if r.batch > 1:
        bits |= REPLACED
    if (
        seen
        and max(elapsed(r.prior_source, r.check), elapsed(r.prior_check, r.check))
        >= LIMIT
    ):
        bits |= OLD
    if got and elapsed(r.source, r.check) >= LIMIT:
        bits |= INCOMING
    if seen and got and (r.command - r.prior) & MASK != 1:
        bits |= GAP
    if seen and got and not 0 < ((r.source - r.prior_source) & MASK) < 1 << 31:
        bits |= SOURCE_ORDER
    return bits


def decode(words, marker, attempts, early):
    """No physical stop or actuator confirmation is inferred from flush times."""
    raw = checked(words)
    require(len(raw) == length(raw[:HEADER]), "M2I1 length")
    count, trigger, cause, last, final = raw[3:HEADER]
    rows = [Tick(*raw[i : i + WIDTH]) for i in range(HEADER, len(raw), WIDTH)]
    # A primary succeeds if its LAST attempt succeeds, even on a retry.
    primary = {a["seq"]: a for a in attempts if not a["channel"]}
    refused = next((s for s, a in primary.items() if a["reason"]), None)
    prior = None
    first = None
    observed = 0
    for i, r in enumerate(rows):
        require(
            r.seq == last - count + 1 + i
            and 4 <= r.flags <= 7
            and [r.session, r.reconnects] == marker[5:7],
            "M2I1 continuity",
        )
        elapsed(marker[7], r.start)
        # The start tick, command lock, DISARM call, sample and supervisor
        # all use one MCU microsecond clock, which may wrap within the span.
        for a, b in pairwise(r[1:7]):
            elapsed(a, b)
        elapsed(r.start, r.check)
        if i:
            elapsed(rows[i - 1].check, r.start)
        require(bool(r.batch) == bool(r.flags & 2), "M2I1 batch")
        if r.flags & 1:
            elapsed(r.prior_source, r.prior_check)
            elapsed(r.prior_check, r.start)
            require(r.seq > START, "M2I1 initial command")
        else:
            require(not any(r[11:14]), "M2I1 unexpected prior")
        if prior is not None:
            require((bool(r.flags & 1), *r[11:14]) == prior, "M2I1 prior")
        if r.batch:
            elapsed(r.source, r.rx)
            elapsed(r.rx, r.take)
            prior = (True, r.command, r.source, r.check)
        else:
            require(not any(r[8:11]), "M2I1 idle command")
            prior = (bool(r.flags & 1), *r[11:14])
        if r.seq < START + 64:
            # These rows also occur in the independently decoded M2C1.
            t = early["takes"][r.seq - START]
            require(
                (t.tick, t.start_us, t.take_us, t.batch, t.accepted)
                == (r.seq, r.start, r.take, r.batch, r.command),
                "M2I1 initial overlap",
            )
            if r.batch:
                w = next(w for w in early["writes"] if w.event == t.selected)
                require(
                    (w.source_us, w.rx_us) == (r.source, r.rx), "M2I1 initial source"
                )
                elapsed(t.adopted_us, r.off_begin)
        if r.rejected:
            require(r.rejected == refused and refused <= r.seq, "M2I1 wrong refusal")
            observed = r.rejected
        require(observed == r.rejected, "M2I1 refusal cleared")
        bits = reason(r)
        if bits and first is None:
            first = (r.seq, bits)
    require((first or (0, 0)) == (trigger, cause), "M2I1 trigger")
    return {
        "rows": rows,
        "trigger": trigger,
        "cause": cause,
        "final_tick": final,
        "first_refusal": refused,
        "observed_refusal": observed or None,
        "refusal_tick_in_window": refused is not None
        and rows[0].seq <= refused <= last,
        "eligible_for_acceptance": False,
    }


def read_spans(span, marker, blocks):
    raw = read_twice(span, OFFSET, HEADER, length, "M2I1")
    result = decode(
        raw, marker, blocks["decoded"]["attempts"], blocks["consume"]["decoded"]
    )
    return {"words": raw, "decoded": result}


def correlate(events, incident):
    """Join selected commands only. No assumption about replaced packet IDs."""
    sent = {(e.command, e.sample_us): e for e in events if e.outcome == host.SENT}
    states = {e.source: e.sample_us for e in events if e.outcome == host.PUBLISHED}
    require(
        len(sent) == sum(e.outcome == host.SENT for e in events),
        "ambiguous M2I1 command",
    )
    require(
        len(states) == sum(e.outcome == host.PUBLISHED for e in events),
        "ambiguous M2I1 state",
    )
    require(incident["first_refusal"] not in states, "M2I1 rejected state published")
    paired = []
    missing = []
    for r in incident["rows"]:
        if r.seq in states:
            require(states[r.seq] == r.sample, "M2I1 state mismatch")
        else:
            missing.append(r.seq)
        if r.flags & 1:
            require((r.prior, r.prior_source) in sent, "M2I1 unknown prior dispatch")
        if r.batch:
            event = sent.get((r.command, r.source))
            require(event is not None and event.source < r.seq, "M2I1 unknown dispatch")
            require(
                not paired or event.ordinal > paired[-1]["host_order"],
                "M2I1 dispatch order",
            )
            paired.append(
                {
                    "tick": r.seq,
                    "command": r.command,
                    "source": event.source,
                    "host_order": event.ordinal,
                    "selected_age_us": elapsed(r.source, r.take),
                    "arrival_to_take_us": elapsed(r.rx, r.take),
                }
            )
    require(paired and len(missing) < len(incident["rows"]), "no matching incident")
    return {"selected": paired, "unseen": missing, "eligible_for_acceptance": False}
