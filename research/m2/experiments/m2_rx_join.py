"""Offline first-refusal correlation. All timestamps use the same MCU micros().
No attribution of ACKs to a segment that was never queued, or to a physical wire time.
"""
from itertools import groupby

if __package__:
    from . import m2_consume_reader as consume, m2_incident_reader as incident
    from . import m2_rx_reader as rx, m2_segment_reader as segments
else:
    import m2_consume_reader as consume, m2_incident_reader as incident
    import m2_rx_reader as rx, m2_segment_reader as segments

window = segments.window
checked, require, elapsed = window.checked, window.require, window.elapsed


def primary(attempts):
    main = [a for a in attempts if a["channel"] == 0]
    for _, group in groupby(main, key=lambda a: a["seq"]):
        yield list(group)


def timeline(group, sample=None):
    """Only the last cumulative ACK visible at a lock is timestamped.
    The first lock has no observed predecessor. A missing lock breaks a pair.
    """
    start = group[0]["start_us"]
    if sample is not None:
        elapsed(sample, start)
    previous = None
    result = []
    for a in group:
        state = a["snapshot"]
        row = dict(attempt=a["index"], reason=a["reason"], outcome=a["outcome"],
                   start_us=a["start_us"], returned_us=a["returned_us"],
                   lock_us=None, ack_at_us=None, ack_vs_rx_sample="unknown",
                   advanced_segments=None, credit_delta=None, writable=None, queued=None,
                   sent=None, credit=None, required_bytes=None, acknowledged=None,
                   ack_vs_attempt_start="unknown")
        if state is not None:
            ack = a["ack_processed_us"]
            locked = state["locked_us"]
            row.update(lock_us=locked, ack_at_us=ack, writable=state["writable"],
                       required_bytes=state["size"], acknowledged=state["acknowledged"],
                       queued=state["queued"], sent=state["sent"], credit=state["credit"])
            if previous is not None:
                row["credit_delta"] = state["credit"] - previous["credit"]
                row["advanced_segments"] = elapsed(previous["acknowledged"], state["acknowledged"])
            if ack is not None:
                # Both are at most half a wrap before the same lock.
                age = elapsed(ack, locked)
                for key, at in (("ack_vs_rx_sample", sample), ("ack_vs_attempt_start", a["start_us"])):
                    if at is not None:
                        gap = elapsed(at, locked)
                        row[key] = "before" if age > gap else "after" if age < gap else "same_us"
        previous = state
        result.append(row)
    return result


def check_ack_completion(attempt, sample, following):
    """A subsequent writer taking the same mutex proves the RX cycle finished."""
    if attempt["ack_vs_rx_sample"] != "after" or following.get("completed_delta") is None:
        return
    lock = elapsed(sample, attempt["lock_us"])
    # Equal microseconds leave the order of snapshot and lock ambiguous.
    if lock >= elapsed(sample, following["sample_us"]):
        return
    ack = elapsed(sample, attempt["ack_at_us"])
    count = following["completed_delta"]
    require(count and following["bytes_delta"]
            and elapsed(sample, following["last_nonempty_completion_us"]) >= ack,
            "ACK without completed receive")
    # If the last of two finishes was empty, the first one alone
    # could have carried the ACK. Equal timestamps cannot prove emptiness.
    last = following["last_nonempty_completion_us"]
    if count == 2 and last != following["last_completed_us"]:
        require(elapsed(sample, last) <= lock, "only nonempty receive after write lock")
    if count == 1:
        end = elapsed(sample, following["last_completed_us"])
        require(ack <= end <= lock, "only receive completed outside ACK/write interval")
        if following["phase"] == "done":
            elapsed(following["lock_us"], attempt["ack_at_us"])


def correlate(group, row, following):
    """In X1 only the locked UART reader can advance the cumulative ACK.
    Its last nonempty completion can include many messages, not a unique ACK.
    """
    sample = row.get("sample_us")
    attempts = timeline(group, sample)
    for attempt in attempts:
        attempt["ack_in_active_read"] = None
        check_ack_completion(attempt, sample, following)
        # Only the observed interval is exclusive. Start and finish
        # can share the writer's microsecond without proving overlap.
        writer = attempt["lock_us"]
        for observed in (row, following):
            start = observed.get("lock_us")
            if writer is None or start is None:
                continue
            end = (observed["sample_us"] if observed["phase"] == "reading"
                   else observed["last_completed_us"])
            require(not 0 < ((writer - start) & 0xffffffff) < elapsed(start, end),
                    "write lock inside receive")
        if attempt["ack_vs_rx_sample"] != "before":
            continue
        ack = attempt["ack_at_us"]
        last = row["last_nonempty_completion_us"]
        age = elapsed(ack, sample)
        if elapsed(last, sample) > age:
            # A newer ACK can already be visible while that RX cycle has
            # not published its completion. The lock has to precede the ACK.
            require(row["phase"] == "reading" and elapsed(row["lock_us"], sample) >= age,
                    "ACK outside receive service")
            attempt["ack_in_active_read"] = True
    return attempts


def read_frozen(span, *, binding, preflight, nonce, session, reconnects, link_ids):
    """Validate all source blocks from one bound page reader, without relabelling."""
    boot, tag = rx.identity(preflight, nonce)
    require(type(binding) is bytes and binding == b"M2I2" + tag + rx.STAMP + boot
            and span.tag == tag, "wrong X1 trial")
    marker = checked(span(3239, 14))
    rt = checked(span(135, 142))
    raw = window.read_twice(span, window.OFFSET, window.HEADER, window.length, "M2W1")
    gates = window.read_twice(span, segments.OFFSET, segments.HEADER, segments.length, "M2G2")
    segments.marker_check(marker, raw, rt, tag, session, reconnects)
    attempts = segments.decode(gates, raw, rt, startup=boot, link_ids=link_ids, session=session)
    commands = consume.read_spans(span, session)
    require(all(w.reconnects == reconnects for w in commands["decoded"]["writes"]),
            "different reconnect generation")
    elapsed(marker[7], commands["decoded"]["takes"][0].take_us)
    ring = window.read_twice(span, incident.OFFSET, incident.HEADER, incident.length, "M2I1")
    info = incident.decode(ring, marker, attempts, commands["decoded"])

    def bound(start, count):
        require(span.tag == tag, "X1 tag changed")
        words = checked(span(start, count))
        if start == 3239:
            require(words == marker, "different inner marker")
        return words

    bound.tag = tag
    pages = rx.read_frozen(bound, binding=binding, preflight=preflight, nonce=nonce,
                           incident=info, session=session, reconnects=reconnects, link_ids=link_ids)
    require(rt == checked(span(135, 142)) and marker == checked(span(3239, 14))
            and span.tag == tag, "changed trial")
    return join(pages["words"], pages["reference"], boot, info, session, attempts)


def join(words, reference, boot, info, session, attempts):
    """Reuse the already verified G2/R1 blocks, avoiding duplicate device reads."""
    decoded = rx.decode(words, reference, boot, info, session)
    target = info["first_refusal"]
    report = dict(hardware_clearance=False, status=decoded["status"], seq=target,
                  rx=decoded["rows"], attempts=[], check_to_send_us=None)
    if target is not None:
        group = next((g for g in primary(attempts) if g[0]["seq"] == target), None)
        require(group is not None, "missing refusal attempts")
        require(group[-1]["reason"] and target < info["final_tick"], "invalid primary refusal")
        row = following = {}
        if decoded["status"] == "covered":
            by_seq = {r["seq"]: r for r in decoded["rows"]}
            row = by_seq[target]
            following = by_seq.get(target + 1, {})
            timing = rx.refusal.review(reference, boot, info)
            check = next(r["check_us"] for r in timing["rows"] if r["seq"] == target)
            report["check_to_send_us"] = elapsed(check, group[0]["start_us"])
        report["attempts"] = correlate(group, row, following)
    return report
