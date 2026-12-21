"""Offline reader for complete, single-session M2W1 traces from the rt02 probe.

Only failures and retries have rows. A missing snapshot is never evidence of
zero writable bytes. The caller supplies the matching frozen M2Q1 words.
"""

OFFSET, HEADER, WIDTH, CAPACITY = 277, 8, 18, 96
MASK = 0xFFFFFFFF


def require(condition, message):
    if not condition:
        raise ValueError(message)


def checked(words):
    values = list(words)
    require(all(type(w) is int and 0 <= w <= MASK for w in values), "expected uint32")
    return values


def length(header):
    require(
        len(header) == HEADER and header[:3] == [0x4D325731, CAPACITY, WIDTH],
        "missing or incompatible frozen M2W1 header",
    )
    require(header[5] <= CAPACITY and not any(header[6:]), "incomplete M2W1 (overflow)")
    return HEADER + WIDTH * header[5]


def elapsed(start, end):
    delta = (end - start) & MASK
    require(delta < 1 << 31, "clock or counter regression")
    return delta


def snapshot(row, previous, geometry):
    _seq, tag, expected, start, end = row[:5]
    reason = tag >> 16
    if reason in (1, 2) or (reason == 5 and (tag >> 8 & 255) == 1):
        require(not any(row[5:]), "unexpected pre-write snapshot")
        return None
    session, locked, sizes, shape, queue = row[5:10]
    require(session == expected and queue >> 24 == 3, "session, ready or capture flags")
    require(elapsed(start, locked) <= elapsed(start, end), "lock outside attempt")
    require(shape == geometry, "geometry mismatch")
    payload, window = shape & 65535, shape >> 16
    queued, sent, credit = queue & 255, queue >> 8 & 255, queue >> 16 & 255
    room, size = sizes & 65535, sizes >> 16
    require(sent <= queued <= window and credit <= 127, "invalid queue")
    require(room == payload * max(0, min(window, credit) - queued), "writable mismatch")
    require(size and (room < size) == (reason == 3), "capacity reason mismatch")
    state = {
        "session": session,
        "locked_us": locked,
        "writable": room,
        "size": size,
        "payload": payload,
        "window": window,
        "queued": queued,
        "sent": sent,
        "credit": credit,
    }
    # Link progress timestamps use k_uptime_get_32(), independent of the micros() wrap.
    for pos, counter, stamp in (
        (10, "polls", "poll_ms"),
        (12, "acknowledged", "ack_ms"),
        (14, "credits", "credit_ms"),
        (16, "retransmits", None),
        (17, "sent_frames", None),
    ):
        state[counter] = row[pos]
        if stamp:
            state[stamp] = row[pos + 1]
        if previous:
            change = elapsed(previous[counter], state[counter])
            if stamp and not change:
                require(
                    previous[stamp] == state[stamp],
                    "timestamp changed without progress",
                )
            elif stamp and (previous[counter] or previous[stamp]):
                elapsed(previous[stamp], state[stamp])
    return state


def check_events(rt, offset, capacity, groups):
    for i in range(capacity):
        pos = offset + 4 * i
        seq, tag, rooms, timing = rt[pos : pos + 4]
        if i >= len(groups):
            require(not any((seq, tag, rooms, timing)), "unexpected M2Q1 event")
            continue
        group = groups[i]
        first, last = group[0], group[-1]
        expected = (
            first["channel"]
            | len(group) << 8
            | first["reason"] << 16
            | last["reason"] << 24
        )
        require(seq == first["seq"] and tag == expected, "M2Q1 event mismatch")
        for attempt, room in ((first, rooms & 65535), (last, rooms >> 16)):
            state = attempt["snapshot"]
            if state:
                require(room == state["writable"], "M2Q1 room mismatch")
            elif attempt["reason"] == 5:
                require(0 < (timing & 65535) <= room < 65535, "short write mismatch")
            else:
                require(room == 65535, "missing lock sentinel")
        # packet[1] persists across lock failures. A first-attempt short
        # write has no pre-write snapshot, only the M2Q1 packet fields.
        if first["reason"] != 5:
            size = next((a["snapshot"]["size"] for a in group if a["snapshot"]), 0)
            require(timing & 65535 == size, "M2Q1 packet size")
        cost = timing >> 16
        duration = elapsed(first["start_us"], last["returned_us"])
        require(cost <= rt[10] and (rt[10] >= 65536 or duration <= cost), "M2Q1 cost")


def decode(words, rt):
    """Return validated attempts and totals. Raise ValueError on incomplete evidence."""
    words, rt = checked(words), checked(rt)
    require(len(words) == length(words[:HEADER]), "M2W1 length")
    require(len(rt) == 142 and rt[0] == 0x4D325131, "M2Q1 header")
    calls, failures = words[3:5]
    geometry = rt[8]
    require(
        not rt[9]
        and (
            not geometry or (1 <= geometry >> 16 <= 4 and 1 <= geometry & 65535 <= 256)
        ),
        "M2Q1 geometry",
    )
    groups, attempts = [], []
    previous = session = None
    for pos in range(HEADER, len(words), WIDTH):
        row = words[pos : pos + WIDTH]
        seq, tag, expected, start, end = row[:5]
        channel, index, reason = tag & 255, tag >> 8 & 255, tag >> 16
        require(
            seq >= 3000 and channel < 13 and reason in (0, 1, 2, 3, 5),
            "attempt tag/session",
        )
        require(session in (None, expected), "mixed sessions")
        session = expected
        elapsed(start, end)
        if attempts:
            elapsed(attempts[-1]["returned_us"], start)
        if index == 1:
            require(reason, "ordinary success in sparse log")
            if groups:
                prior = groups[-1][-1]
                require(
                    (prior["seq"], prior["channel"]) < (seq, channel), "report order"
                )
                require(
                    seq != prior["seq"] or prior["channel"] or not prior["reason"],
                    "secondary report after primary loss",
                )
            groups.append([])
        else:
            bulk = channel in (2, 6)
            require(
                groups
                and index == len(groups[-1]) + 1
                and index <= (4 if not channel or bulk else 3),
                "retry index",
            )
            prior = attempts[-1]
            require(
                (seq, channel) == (prior["seq"], prior["channel"])
                and prior["reason"] in ((1, 2, 3) if not channel else (3,)),
                "illegal retry",
            )
            # The last deadline check precedes attemptUs and can be preempted.
            budget = 3400 if not channel else 4200 if bulk else 2700
            require(
                elapsed(groups[-1][0]["start_us"], prior["returned_us"]) < budget,
                "retry after deadline",
            )
        state = snapshot(row, previous, geometry)
        if state:
            previous = state
            require(
                all(
                    not a["snapshot"] or a["snapshot"]["size"] == state["size"]
                    for a in groups[-1]
                ),
                "retry size changed",
            )
        attempt = {
            "seq": seq,
            "channel": channel,
            "index": index,
            "reason": reason,
            "expected_session": expected,
            "start_us": start,
            "returned_us": end,
            "snapshot": state,
        }
        groups[-1].append(attempt)
        attempts.append(attempt)

    total = 0
    for ch in range(13):
        pos = 13 + 5 * ch
        count, ok, retries, blocked, recovered = rt[pos : pos + 5]
        events = [g for g in groups if g[0]["channel"] == ch]
        rescued = sum(g[-1]["reason"] == 0 for g in events)
        require(
            count >= len(events)
            and ok == count - len(events) + rescued
            and retries == sum(len(g) - 1 for g in events)
            and recovered == rescued
            and blocked == sum(g[0]["reason"] == 3 for g in events),
            f"M2Q1 channel {ch}",
        )
        if ch:
            require(count <= rt[14], "secondary count exceeds primary successes")
        total += count + retries
    require(
        total == calls and failures == sum(bool(a["reason"]) for a in attempts),
        "M2W1 totals",
    )
    require(geometry or calls == failures, "missing geometry")
    primary = [g for g in groups if not g[0]["channel"]]
    lost = [g for g in groups if g[-1]["reason"]]
    require(rt[11:13] == [len(primary), len(lost)], "M2Q1 event totals")
    check_events(rt, 78, 12, primary)
    check_events(rt, 126, 4, lost)
    return {
        "attempts": attempts,
        "calls": calls,
        "failures": failures,
        "session": session,
    }


def read_twice(span, offset, width, length_of, name):
    """Never reuse a first-pass header or tail to satisfy the second pass."""
    header = checked(span(offset, width))
    size = length_of(header)
    words = header + checked(span(offset + width, size - width))
    require(
        len(words) == size and words == checked(span(offset, size)), "unstable " + name
    )
    return words


def scalar_span(read):
    return lambda start, count: [read(i) for i in range(start, start + count)]


def read_frozen(read, rt):
    """Read exactly the used prefix twice via a caller-supplied absolute word reader."""
    return decode(read_twice(scalar_span(read), OFFSET, HEADER, length, "M2W1"), rt)


def collect_idle(
    controller,
    monotonic,
    *,
    trace=None,
    with_consume=False,
    capture=None,
    paged=False,
    diagnostic=False,
):
    """Post-window adapter for rt02's shadow controller. No device discovery.

    Both blocks are immutable behind the board's freeze flags. Read each twice
    and keep the original words as well as the validated interpretation. This
    is a bounded diagnostic read, never an idle pulse or a request to arm.
    M2P1 checks the latest feedback at each call boundary. During each call
    the bound RX recorder also checks whether a sample expired before its
    successor was published. Without an observed update, the last checked
    sample must still be fresh. The 15 s deadline rejects late results,
    it cannot preempt a blocked driver.

    Optional trace is a caller-owned dict. All timestamps are monotonic
    seconds. The final check has index None and no RPC. When requested,
    M2C1 uses the same fresh-state checks and 15 s budget as M2Q1 and M2W1.
    """
    start = monotonic()
    if trace is not None:
        trace.update(start=start, checks=[], failure=None, detail=None)
    try:
        return _collect_idle(
            controller,
            monotonic,
            start + 15.0,
            trace,
            with_consume,
            capture,
            paged,
            diagnostic,
        )
    except Exception as exc:
        if trace is not None:
            trace.update(failure=type(exc).__name__, detail=str(exc))
        raise
    finally:
        if capture is not None:
            capture.trace.finish_read_window()
        if trace is not None:
            trace["end"] = monotonic()


def _collect_idle(
    controller,
    monotonic,
    deadline,
    trace,
    with_consume,
    capture,
    paged,
    diagnostic=False,
):
    require(
        not diagnostic or (paged is True and with_consume and capture is not None),
        "M2W4 requires paged capture",
    )
    last_seq = 183350  # rt02 FINISH, after the 180000-tick measurement window

    def remaining(index=None, *, final=False):
        nonlocal last_seq
        before = monotonic()
        record = None
        if trace is not None:
            record = {"index": index, "lock_start": before}
            trace["checks"].append(record)
        lock = controller.lock if capture is None else capture.trace.lock
        acquire = lock.acquire if capture is None else capture.acquire
        try:
            if before >= deadline:
                raise TimeoutError("incomplete frozen trace")
            if not acquire(timeout=deadline - before):
                raise TimeoutError("controller lock timeout")
        except Exception:
            if record is not None:
                record["lock_end"] = monotonic()
            raise
        try:
            now = monotonic()
            if record is not None:
                record["lock_end"] = now
            fb = controller.feedback
            if controller.stop_event.is_set():
                raise RuntimeError("controller stopped")
            if (
                controller.mode != "shadow"
                or controller.arm_pending
                or not fb
                or fb.enabled
                or fb.seq < last_seq
            ):
                raise RuntimeError("controller is not idle and past the window")
            if not 0 <= now - controller.rx_time < 0.075:
                raise RuntimeError("stale feedback")
            if capture is not None:
                capture.check_epoch(controller)
                # A long page can outlast a stale interval. RX publications
                # advance this proof even while the reader is outside the lock.
                capture.trace.check_read_window(controller.rx_time, now)
                if final:
                    capture.trace.finish_read_window()
            last_seq = fb.seq
        except Exception:
            # Retire the observer before a waiting publication acquires the
            # lock. A recovery after this failure is outside the read window.
            if capture is not None:
                capture.trace.finish_read_window()
            raise
        finally:
            lock.release()
        start = monotonic()
        if start >= deadline:
            raise TimeoutError("incomplete frozen trace")
        return start, record

    def call(index, request=None):
        start, record = remaining(index)
        is_page = request is not None
        if record is not None:
            record["call_start"] = start
            if is_page:
                record["page"] = pages.ordinal
        timeout = min(0.2, deadline - start)
        try:
            rpc = controller.bridge if capture is None else capture.rpc
            value = rpc.call(
                "duck_m2_page" if is_page else "duck_m2_read",
                request if is_page else index,
                timeout=timeout,
            )
        finally:
            if record is not None:
                record["call_end"] = monotonic()
        if is_page:
            # The client may spend time connecting outside its response timeout.
            if monotonic() - start >= timeout:
                raise TimeoutError("late M2P1 response")
            remaining()
        return value

    if paged:
        require(capture is not None and with_consume, "M2P1 requires capture")
        if __package__:
            from .m2_page_reader import Pages
        else:
            from m2_page_reader import Pages

        pages = Pages(capture.tag, call)
        span = pages
    else:
        span = scalar_span(call)

    def rt_words():
        return checked(span(135, OFFSET - 135))

    if capture is not None:
        require(with_consume, "capture requires M2C1")
        initial = capture.read_marker(span)
    rt = rt_words()
    require(rt[0] == 0x4D325131, "M2Q1 not published")
    if diagnostic:
        if __package__:
            from . import m2_capture_reader as binding
            from . import m2_pool_reader as pool
        else:
            import m2_capture_reader as binding
            import m2_pool_reader as pool
        raw = checked(span(OFFSET, pool.WORDS))
        require(
            len(raw) == pool.WORDS and raw == checked(span(OFFSET, pool.WORDS)),
            "M2W4 changed during read",
        )
        require(rt == rt_words(), "M2Q1 changed during diagnostic read")
        require(initial == capture.read_marker(span), "unstable M2B1")
        require(
            checked(span(binding.OFFSET, 1)) == [binding.MAGIC], "capture disappeared"
        )
        result = pool.decode(raw, rt, initial)
        remaining(final=True)
        return {
            "rt": rt,
            "words": raw,
            "marker": initial,
            "decoded": result,
            "eligible_for_acceptance": False,
        }
    raw = read_twice(span, OFFSET, HEADER, length, "M2W1")
    result = decode(raw, rt)
    collected = {"rt": rt, "words": raw, "decoded": result}
    if with_consume:
        if __package__:
            from . import m2_consume_reader as consume
        else:
            import m2_consume_reader as consume

        collected["consume"] = consume.read_spans(span, result["session"])
    require(rt == rt_words(), "M2Q1 changed during window read")
    if capture is not None:
        collected["capture"] = capture.finish_spans(span, initial, collected)
    remaining(final=True)
    return collected
