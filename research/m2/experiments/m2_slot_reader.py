"""Offline M2C2 review. A pick observes the command slot, not actuator output."""
import hashlib
import struct

if __package__:
    from . import m2_consume_reader as early, m2_slot_match as proof, m2_startup_reader as startup
    from .m2_window_reader import MASK, checked, elapsed, read_twice, require
else:
    import m2_consume_reader as early
    import m2_slot_match as proof
    import m2_startup_reader as startup
    from m2_window_reader import MASK, checked, elapsed, read_twice, require

STAMP = b"b1b30818d9136d7e153e77f0921330a6bc1f6f702c398504223084344a7f4710"
OFFSET, HEADER, WIDTH, CAPACITY = 5456, 20, 7, 64
MAGIC, AFTER = 0x4D324332, 8
COMPACT_STAMP = b"ac6e4a5f4efea772d16aded7598d3c9080a5620092512099ed567e2c04801a42"
COMPACT_OFFSET, COMPACT_MAGIC, COMPACT_WIDTH = OFFSET + HEADER + WIDTH*CAPACITY, 0x4D324333, 4


def compact_length(h):
    require(len(h) == HEADER and h[:3] == [COMPACT_MAGIC, CAPACITY, COMPACT_WIDTH]
            and h[3] <= CAPACITY and h[15] == AFTER, "M2C3 header")
    return HEADER + COMPACT_WIDTH*h[3]


def expand(words):
    w = checked(words)
    require(len(w) == compact_length(w[:HEADER]), "M2C3 size")
    out = [MAGIC, CAPACITY, WIDTH, *w[3:HEADER]]
    count, end, last = w[3], w[4], w[8]
    require(count <= end, "M2C3 event count")
    for index in range(count):
        pos = HEADER + index*COMPACT_WIDTH
        meta, at, command, source = w[pos:pos+COMPACT_WIDTH]
        back = (meta >> 16) & 255
        require(back <= min(CAPACITY, last), "M2C3 unrepresentable event")
        tick = last+1-back if back else 0
        out.extend((end-count+index+1, tick, at, (at-(meta & 65535)) & MASK,
                    command, source, meta >> 24))
    return out


def length(h):
    require(len(h) == HEADER and h[:3] == [MAGIC, CAPACITY, WIDTH]
            and h[3] <= CAPACITY and h[15] == AFTER, "M2C2 header")
    return HEADER + WIDTH * h[3]


def review(words, raw, *, boot, session, reconnects, final, incident=None, budget=None):
    """Caller supplies the host file paired by the same trial's outer archive."""
    w = checked(words)
    require(len(w) == length(w[:HEADER]), "M2C2 size")
    count, end, trigger, target, anchor, last = w[3:9]
    checked([session, reconnects, final])
    require(session != MASK and w[12:14] == [session, reconnects] and w[9] == final
            and type(boot) is bytes and len(set(boot)) > 1
            and struct.pack("<4I", *w[16:20]) == boot, "M2C2 identity")
    require(not w[14], f"M2C2 incomplete or inconsistent window flags={w[14]}")
    require(not any(w[10:12]), "M2C2 rejected callback")
    require(0 < count <= end and 3064 <= last <= final, "M2C2 bounds")
    if trigger:
        require(3064 <= trigger <= last == min(final, trigger + AFTER)
                and end-count < anchor < target <= end, "M2C2 trigger bounds")
    else:
        require(not (target or anchor) and last == final, "M2C2 missing trigger")
    writes, takes, pending, selected = [], [], [], {}
    previous = prior = gap = None
    for index in range(count):
        pos = HEADER + index * WIDTH
        event, tick, at, begin, cmd, src, batch = w[pos:pos+WIDTH]
        require(event == end-count+1+index, "M2C2 order")
        elapsed(begin, at)
        if previous is not None:
            elapsed(previous, at)
        previous = at
        if not tick:
            require(not batch, "M2C2 write")
            pending.append(early.Write(event, cmd, src, begin, begin, at, session, reconnects))
            continue
        require(tick >= 3000 and (not takes or tick == takes[-1].tick + 1), "M2C2 tick")
        if takes:
            elapsed(takes[-1].take_us, begin)
        # The ring can begin midway through one batch. Do not attribute that prefix.
        partial = not takes and count < end and len(pending) < batch
        require(partial or len(pending) == batch, "M2C2 batch")
        if pending:
            require((cmd, src) == (pending[-1].seq, pending[-1].source_us), "M2C2 selection")
            selected[tick] = pending[-1]
        if not batch:
            require(not (cmd or src), "M2C2 empty pick")
        if partial:
            require(not trigger or event < anchor, "M2C2 missing prior writes")
        elif batch:
            if (prior and tick > 3063 and (cmd-prior.accepted) & MASK != 1 and not gap):
                gap = tick, event, prior.event
            writes.extend(pending)
        # Only fields used by screen are populated. This page has no adoption stamps.
        pick = early.Take(event, tick, begin, begin, at, batch, 0, cmd, 0, 0, session)
        takes.append(pick)
        if batch and not partial:
            prior = pick
        pending.clear()
    require(takes and not pending and takes[-1].tick == last, "M2C2 tail")
    require((gap or (0, 0, 0)) == (trigger, target, anchor), "M2C2 cannot reproduce trigger")
    events = early.host.decode(raw)
    sent = [r for r in events if r.outcome == early.host.SENT]
    overlap = []
    by_tick = {t.tick: t for t in takes}
    if budget is not None:
        rows = list(budget["rows"].values())
        if "refusal_tick" in budget:
            rows.append(budget["refusal_tick"])
        matched = set()
        for row in rows:
            take = by_tick.get(row["seq"])
            if take is not None:
                require(take.start_us == row["start_us"], "slot budget tick")
                elapsed(take.take_us, row["sample_us"])
                matched.add(take.tick)
    if incident is not None:
        # A separately decoded M2I1 may have frozen long before this jump.
        require(incident["final_tick"] == final, "M2C2 incident generation")
        for row in incident["rows"]:
            require((row.session, row.reconnects) == (session, reconnects), "M2C2 incident session")
            t = by_tick.get(row.seq)
            if t is None:
                continue
            require((t.start_us, t.take_us, t.batch, t.accepted)
                    == (row.start, row.take, row.batch, row.command), "M2C2 incident tick")
            got = selected.get(t.tick)
            if got:
                require((got.source_us, got.rx_us) == (row.source, row.rx), "M2C2 incident write")
            elif row.batch:  # A partially evicted first batch cannot corroborate this write.
                continue
            overlap.append(t.tick)
    result = proof.screen(sent, dict(writes=writes, takes=takes))
    require(result["status"] == "checked", "M2C2 source chronology")
    # The host can contain 90k commands outside this small ring.
    if budget is not None:
        result["budget_overlap"] = sorted(matched)
    result["outside_or_unseen"] = len(result.pop("unobserved"))
    result.update(trigger=trigger or None, final_tick=final, incident_overlap=overlap,
                  hardware_clearance=False)
    return result


def identity(binding, preflight, nonce, *, compact=False):
    require(type(compact) is bool, "slot format")
    stamp = COMPACT_STAMP if compact else STAMP
    require(type(preflight) is bytes and len(preflight) == 212 and type(nonce) is bytes
            and len(nonce) == 16 and any(nonce), "M2C2 preflight")
    boot = startup._decode(preflight[:20], preflight[20:], stamp)
    tag = hashlib.sha256(b"M2Q1-trial" + preflight + nonce).digest()[:16]
    require(type(binding) is bytes and binding == b"M2I2"+tag+stamp+boot, "slot binding")
    return boot, tag


def collect(span, tag, session, reconnects, *, compact=False):
    def read(offset, size):
        data = checked(span(offset, size))
        require(len(data) == size and span.tag == tag, "M2C2 span")
        return data

    marker = read(3239, 14)
    require(marker[0] == 0x4D324231 and struct.pack("<4I", *marker[1:5]) == tag
            and marker[5:7] == [session, reconnects] and marker[8] == 2999 and marker[9]
            and marker[10] in (1000000, 2000000)
            and marker[10:] == [marker[10], marker[10], 0, 0], "M2C2 marker")
    if compact:
        words = read_twice(read, COMPACT_OFFSET, HEADER, compact_length, "M2C3")
        require(not any(words[10:12]) and not words[14], "M2C3 unusable window")
        expand(words)  # Reject overflow before reporting a complete capture.
    else:
        words = read_twice(read, OFFSET, HEADER, length, "M2C2")
    require(marker == read(3239, 14), "M2C2 marker changed")
    return marker, words


def read_frozen(span, raw, *, binding, preflight, nonce, session, reconnects, final, incident=None):
    boot, tag = identity(binding, preflight, nonce)
    _, words = collect(span, tag, session, reconnects)
    return dict(words=tuple(words), decoded=review(
        words, raw, boot=boot, session=session, reconnects=reconnects, final=final, incident=incident))
