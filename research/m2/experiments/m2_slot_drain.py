"""One stopped C3 readout or local socketpair replay. No connect or retry.

The original stop page has priority. Any diagnostic failure leaves that
observation intact. Expensive host/incident matching follows stream closure.
"""
import select
import socket
import threading
import time
import uuid

if __package__:
    from . import m2_readout, m2_slot_reader as slots, m2_terminal_reader as terminal
    from .m2_page_reader import HEADER, SIZE, Pages
    from .m2_window_reader import checked, require
else:
    import m2_readout
    import m2_slot_reader as slots
    import m2_terminal_reader as terminal
    from m2_page_reader import HEADER, SIZE, Pages
    from m2_window_reader import checked, require

BUDGET_NS = 200_000_000
MAX_EXTRA = 27


def drain(stream, stopped, *, stop_return_ns, binding, preflight, nonce,
          session, reconnects, command, final, ordinal, compact=False, clock=time.monotonic_ns):
    """Consume the original private endpoint once. Keep the same 200 ms deadline."""
    with stream:
        require(stream.family == socket.AF_UNIX and stream.type == socket.SOCK_STREAM
                and not stream.getsockname() and not stream.getpeername(), "socketpair only")
        stream.setblocking(False)
        rpc = m2_readout.Readout("", stopped, threading.RLock())
        rpc.stream, rpc.seq = stream, ordinal
        return _drain(rpc, stop_return_ns, binding, preflight, nonce, session,
                      reconnects, command, final, ordinal, compact, clock)


def drain_bound(rpc, original, *, stop_return_ns, binding, preflight, nonce,
                session, reconnects, command, final, ordinal):
    """Claim and close the original stream even if the terminal exchange fails."""
    try:
        require(not rpc.closed and rpc.with_stages == "slot" and rpc.segment_start == 4202
                and rpc.seq == ordinal and rpc.tag == binding[4:20]
                and original is not None and rpc.stream is original and not rpc.lock._is_owned(), "wrong C3 stream")
        rpc.closed = True
        return _drain(rpc, stop_return_ns, binding, preflight, nonce, session,
                      reconnects, command, final, ordinal, True, time.monotonic_ns)
    finally:
        rpc.close()
        if original is not None and original is not rpc.stream:
            original.close()


def _drain(rpc, stop_return_ns, binding, preflight, nonce, session,
           reconnects, command, final, ordinal, compact, clock):
    stream, stopped = rpc.stream, rpc.stop
    require(stopped.is_set() and type(stop_return_ns) is int
            and 0 < stop_return_ns <= clock(), "stop has not returned")
    checked([session, reconnects, command, ordinal, final])
    require(2 <= ordinal < 2**32-1-MAX_EXTRA and session != slots.MASK,
            "invalid trial position")
    boot, tag = slots.identity(binding, preflight, nonce, compact=compact)
    deadline = stop_return_ns + BUDGET_NS
    calls = []

    def stamp(end):
        now = clock()
        if now >= end:
            raise TimeoutError("terminal budget exhausted")
        return now

    def remaining(end):
        return (end-stamp(end))/1e9

    def wait(end, write):
        if not any(select.select([] if write else [stream], [stream] if write else [],
                                 [], remaining(end))):
            raise TimeoutError("terminal budget exhausted")
        remaining(end)

    def fetch(offset, request):
        remaining(deadline)
        require(stopped.is_set() and rpc.stream is stream
                and len(calls) <= (17 if compact else MAX_EXTRA), "invalid drain state")
        require(not select.select([stream], [], [], 0)[0], "unexpected pending data")
        magic, trial, seq, start, count = HEADER.unpack(request)
        require((magic, trial, seq, start) == (b"M2P1", tag, rpc.seq, offset),
                "drain sequence")
        calls.append((seq, start, count, stamp(deadline)-stop_return_ns))
        return rpc._wire("duck_m2_page", request, deadline, wait, remaining,
                         terminal=len(calls) == 1)

    page = fetch(terminal.OFFSET, HEADER.pack(b"M2P1", tag, ordinal, terminal.OFFSET, 16))
    result = dict(terminal=page.hex(), terminal_ns=stamp(deadline)-stop_return_ns, requests=calls,
                  hardware_clearance=False, physical_release_verified=False)
    if page == bytes(SIZE):
        return dict(result, status="no_snapshot")
    ack = terminal._decode_page(page, tag, ordinal, session, reconnects, command, boot)
    result["observation"] = ack
    if (not ack["adopted"] or ack["tick"] <= final or ack["later_command"]
            or ack["repeated_zero"] or ack["overwritten"]):
        return dict(result, status="no_unambiguous_adoption")
    spans = Pages(uuid.UUID(bytes=tag), fetch)
    spans.ordinal = ordinal
    try:
        marker, words = slots.collect(spans, tag, session, reconnects, compact=compact)
        elapsed = stamp(deadline)-stop_return_ns
    except (ValueError, OSError, RuntimeError, OverflowError) as exc:
        return dict(result, status="incomplete", error=type(exc).__name__,
                    elapsed_ns=clock()-stop_return_ns)
    return dict(result, status="collected", marker=marker, words=words, elapsed_ns=elapsed)


def review(record, raw, *, binding, preflight, nonce, session, reconnects,
           command, final, ordinal, compact=False, incident=None, budget=None):
    """Offline after close. Rebuild the complete expected page schedule."""
    boot, tag = slots.identity(binding, preflight, nonce, compact=compact)
    require(record["status"] == "collected" and record["hardware_clearance"] is False
            and record["physical_release_verified"] is False, "no complete drain")
    ack = terminal._decode_page(bytes.fromhex(record["terminal"]), tag, ordinal, session,
                                reconnects, command, boot)
    require(ack == record["observation"] and ack["adopted"] and ack["tick"] > final
            and not (ack["later_command"] or ack["repeated_zero"] or ack["overwritten"]),
            "terminal evidence")
    expected = [(ordinal, terminal.OFFSET, 16)]

    def span(start, size):
        for off in range(0, size, 40):
            expected.append((ordinal+len(expected), start+off, min(40, size-off)))
        if start == 3239:
            return record["marker"]
        pos = start-(slots.COMPACT_OFFSET if compact else slots.OFFSET)
        return record["words"][pos:pos+size]

    span.tag = tag
    _, words = slots.collect(span, tag, session, reconnects, compact=compact)
    require(words == record["words"], "extra slot data")
    requests = record["requests"]
    require([tuple(x[:3]) for x in requests] == expected, "drain page order")
    times = [requests[0][3], record["terminal_ns"], *(x[3] for x in requests[1:]),
             record["elapsed_ns"]]
    require(all(type(t) is int and 0 <= t < BUDGET_NS for t in times)
            and times == sorted(times), "drain timing")
    return slots.review(slots.expand(words) if compact else words, raw, boot=boot, session=session, reconnects=reconnects,
                        final=final, incident=incident, budget=budget)


def archived(record, raw, *, observation, marker, incident, ordinal, binding, preflight,
             nonce, command, budget):
    """Keep incomplete observations separate from a reviewed slot window."""
    require(type(record) is dict and record.get("terminal") == observation["page"]
            and record.get("terminal_ns") == observation["page_return_ns"]-observation["stop_return_ns"]
            and record.get("hardware_clearance") is False
            and record.get("physical_release_verified") is False, "wrong C3 observation")
    session, reconnects = marker[5:7]
    final = incident["final_tick"]
    boot, tag = slots.identity(binding, preflight, nonce, compact=True)
    status = record.get("status")
    base = {"status", "terminal", "terminal_ns", "requests", "hardware_clearance",
            "physical_release_verified"}
    calls = record.get("requests")
    require(type(calls) is list and 1 <= len(calls) <= 18
            and all(type(r) is list and len(r) == 4
                    and all(type(x) is int for x in r) for r in calls)
            and calls[0][:3] == [ordinal, terminal.OFFSET, 16], "C3 page schedule")
    elapsed = record["terminal_ns"]
    require(type(elapsed) is int and 0 <= calls[0][3] <= elapsed < BUDGET_NS,
            "C3 terminal deadline")
    summary = dict(status=status, hardware_clearance=False, pages=len(calls)-1)
    if status == "no_snapshot":
        require(set(record) == base and len(calls) == 1
                and record["terminal"] == bytes(SIZE).hex(), "unexpected C3 snapshot")
        return summary
    base.add("observation")
    ack = terminal._decode_page(bytes.fromhex(record["terminal"]), tag, ordinal,
                                session, reconnects, command, boot)
    require(ack == record.get("observation"), "changed C3 terminal")
    eligible = (ack["adopted"] and ack["tick"] > final and not ack["later_command"]
                and not ack["repeated_zero"] and not ack["overwritten"])
    if not eligible:
        require(status == "no_unambiguous_adoption" and set(record) == base
                and len(calls) == 1, "C3 without adoption")
        return summary
    if status == "incomplete":
        require(set(record) == base | {"error", "elapsed_ns"}
                and type(record["error"]) is str and record["error"]
                and type(record["elapsed_ns"]) is int, "partial C3 evidence")
        for seq, offset, size, stamp in calls[1:]:
            require(elapsed <= stamp < BUDGET_NS, "late C3 request")
            elapsed = stamp
        require(record["elapsed_ns"] >= elapsed, "C3 failure clock")
        # After a failure the header may not have arrived. Accept only a
        # prefix of a legal read schedule, never infer the missing words.
        require(any(_prefix(calls, ordinal, n) for n in range(slots.CAPACITY+1)),
                "C3 incomplete schedule")
        return dict(summary, error=record["error"])
    require(status == "collected" and set(record) == base | {"marker", "words", "elapsed_ns"}
            and record["marker"] == marker and type(record["words"]) is list, "wrong C3 generation")
    detail = review(record, raw, binding=binding, preflight=preflight, nonce=nonce,
                    session=session, reconnects=reconnects, command=command, final=final,
                    ordinal=ordinal, compact=True, incident=incident, budget=budget)
    return dict(summary, detail=detail)


def _prefix(calls, ordinal, count):
    base = slots.COMPACT_OFFSET
    total = slots.HEADER + slots.COMPACT_WIDTH*count
    spans = [(3239, 14), (base, slots.HEADER), (base+slots.HEADER, total-slots.HEADER),
             (base, total), (3239, 14)]
    pages = [(start+i, min(40, size-i)) for start, size in spans for i in range(0, size, 40)]
    return len(calls)-1 <= len(pages) and all(
        r[:3] == [ordinal+n, *pages[n-1]] for n, r in enumerate(calls[1:], 1))
