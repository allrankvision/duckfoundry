"""Decode frozen MCU RX observations. Does not establish liveness or power state."""
import hashlib
import struct
import uuid

if __package__:
    from . import m2_startup_reader as startup
    from . import m2_link_reader as link, m2_refusal_reader as refusal
else:
    import m2_startup_reader as startup
    import m2_link_reader as link, m2_refusal_reader as refusal

checked, elapsed, require = refusal.checked, refusal.elapsed, refusal.require
OFFSET, MAGIC = 5356, 0x4D325831
STAMP = b"2da2ce8979a0d4cfbc918194cb93b4b8b79477f8f52aa81ef4f5c1fb8928283f"


def decode(words, reference, boot, incident, session):
    data, ref = checked(words), checked(reference)
    checked([session])
    info = refusal.review(ref, boot, incident)
    require(len(data) == 40 and data[0] == MAGIC and data[1:10] == ref[1:10], "X1 identity")
    rows = []
    previous = None
    if not info["rows"]:
        require(not any(data[10:]), "X1 no coverage")
    for i, tick in enumerate(info["rows"]):
        raw = data[10 + i * 10:20 + i * 10]
        if not any(raw):
            rows.append({"seq": tick["seq"], "phase": "unknown"})
            previous = None
            continue
        at, cycle, phase, start, lock, end, total, last, generation, change = raw
        require(phase in (1, 2, 3) and generation == session, "X1 phase or session")
        elapsed(tick["check_us"], at)
        if i < 2:
            elapsed(at, ref[20 + i * 10])
        if phase == 1:
            require(not lock, "X1 lock not acquired")
        points = ([start, lock, end] if phase == 3 else
                  [end, start, lock] if phase == 2 else [end, start])
        require(sum(elapsed(a, b) for a, b in zip(points, points[1:] + [at]))
                == elapsed(points[0], at), "X1 timestamps")
        delta = completed = None
        if previous:
            prev = previous
            elapsed(prev[0], at)
            advance = elapsed(prev[1], cycle)
            completed = advance + int(phase == 3) - int(prev[2] == 3)
            require(completed >= 0 and change == prev[9], "X1 discontinuity")
            if not advance:
                require(phase >= prev[2] and start == prev[3]
                        and (prev[2] == 1 or lock == prev[4]), "X1 cycle")
            delta = elapsed(prev[6], total)
            if not completed:
                require(raw[5:] == prev[5:], "X1 no completion")
            else:
                elapsed(prev[0], end)
                if delta:
                    # Trace::finish publishes the same "now" for both
                    # timestamps whenever the cycle consumed bytes.
                    require(completed != 1 or last == end, "X1 split completion")
                    if phase == 3 and last != end:
                        elapsed(last, start)
                    require(elapsed(prev[0], last) <= elapsed(prev[0], end), "X1 data")
                else:
                    require(last == prev[7], "X1 empty")
        rows.append(dict(seq=tick["seq"], sample_us=at, cycle=cycle,
                         phase=("waiting", "reading", "done")[phase - 1],
                         start_us=start, lock_us=None if phase == 1 else lock,
                         last_completed_us=end, completed_delta=completed,
                         bytes_delta=delta, last_nonempty_completion_us=last,
                         session=generation, last_change_us=change))
        previous = raw
    return dict(status=info["status"], rows=rows, hardware_clearance=False)


def decode_startup(request, reply):
    return startup._decode(request, reply, STAMP)


def identify(raw):
    require(type(raw) is bytes and len(raw) == 212, "X1 startup")
    return decode_startup(raw[:20], raw[20:])


def record(bridge, path):
    return startup._record(bridge, path, lambda b: startup._read(b, decode_startup))


def trial_tag(raw, nonce):
    return uuid.UUID(bytes=identity(raw, nonce)[1])


def identity(raw, nonce):
    """Validate the startup bytes for this specific build and derive its trial tag."""
    boot = identify(raw)
    require(type(nonce) is bytes and len(nonce) == 16 and any(nonce), "X1 nonce")
    return boot, hashlib.sha256(b"M2Q1-trial" + raw + nonce).digest()[:16]


def read_frozen(span, *, binding, preflight, nonce, incident, session, reconnects, link_ids):
    boot, expected = identity(preflight, nonce)
    tag = span.tag
    checked([session, reconnects])
    require(type(tag) is bytes and len(tag) == 16 and any(tag) and tag == expected
            and type(boot) is bytes and len(boot) == 16 and len(set(boot)) > 1
            and type(binding) is bytes and binding == b"M2I2" + tag + STAMP + boot,
            "X1 binding")
    marker = checked(span(3239, 14))
    require(len(marker) == 14 and marker[0] == 0x4D324231
            and struct.pack("<4I", *marker[1:5]) == tag
            and marker[5:7] == [session, reconnects] and marker[8] == 2999 and marker[9]
            and marker[10] in (1000000, 2000000)
            and marker[10:] == [marker[10], marker[10], 0, 0], "X1 generation")
    ids = checked(span(link.OFFSET, link.WORDS))
    link.decode(ids, marker, startup=boot, link_ids=link_ids)
    ref = checked(span(refusal.OFFSET, 40))
    page = checked(span(OFFSET, 40))
    require(page == checked(span(OFFSET, 40)) and ref == checked(span(refusal.OFFSET, 40))
            and ids == checked(span(link.OFFSET, link.WORDS))
            and marker == checked(span(3239, 14)) and span.tag == tag, "X1 unstable")
    return {"words": tuple(page), "reference": tuple(ref),
            "decoded": decode(page, ref, boot, incident, session)}
