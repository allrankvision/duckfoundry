"""Instrument an archived simulator copy only."""

import csv

if __package__:
    from .m2_host_timing import require
else:
    from m2_host_timing import require


def patch(lib, replace):
    link = lib / "seriallink/link.cpp"
    link.write_text(
        replace(
            link.read_text(),
            "        rxCount += f.len;",
            """
        rxCount += f.len;
        if (f.len == 98) {
            extern void traceIncoming(const uint8_t*, size_t);
            traceIncoming(f.payload, rxCount);
        }""",
        )
    )
    bridge = lib / "bridge.h"
    bridge.write_text(
        replace(
            bridge.read_text(),
            "        const bool received = server->get_rpc(req);",
            """        const unsigned availableBefore = link_transport->link.available();
        const unsigned decodeAt = micros();
        const bool received = server->get_rpc(req);
        if (received) decodeTrace::note(decodeTrace::Decode, decodeAt, availableBefore, req.size);""",
        )
    )


def inspect(raw, callbacks, frozen, matched):
    """Join individual trace records to the frozen, isolated DISARM stream."""
    ready = {}
    calls = {}
    before = {}
    after = {}
    decodes = []
    prior = 0
    for index, (label, *fields) in enumerate(csv.reader(raw.decode().splitlines())):
        ordinal, kind, at, a, b, c = map(int, fields)
        require(label == "decode" and ordinal == index and prior <= at, "decode order")
        prior = at
        if kind == 1:
            require(a not in ready and b >= 98 and 0 < c <= at, "link acceptance")
            ready[a] = (index, at, b, c)
        elif kind == 2:
            require(0 < a <= at and c > 0, "decode completion")
            if c == 98:
                decodes.append((index, at, a, b))
        elif kind == 3:
            require(
                a not in calls and c == 80 and len(decodes) == len(calls) + 1,
                "callback shape",
            )
            decoded = decodes[-1]
            require(
                decoded[0] + 1 == index and a in ready and ready[a][1] <= decoded[2],
                "callback decode",
            )
            calls[a] = (at, b, decoded)
        elif kind == 4:
            require(a not in before and len(before) == len(after), "before take")
            before[a] = (index, at, b, c)
        elif kind == 5:
            require(
                a in before and before[a][0] + 1 == index and before[a][3] == b,
                "after take",
            )
            after[a] = (at, b, c)
        else:
            raise ValueError("unknown decode event")
    order = [cmd for _, cmd, _, _ in callbacks]
    require(
        bool(order)
        and list(ready) == list(calls) == order
        and len(decodes) == len(order)
        and len(before) == len(after),
        "incomplete decode trace",
    )
    for rx, cmd, _, pending in callbacks:
        require(calls[cmd][0] <= rx and calls[cmd][1] == pending, "callback identity")
    takes = {t.tick: t for t in frozen["takes"]}
    for tick, t in takes.items():
        require(
            tick in after
            and before[tick][1] <= t.take_us <= after[tick][0]
            and after[tick][1:] == (t.batch, t.accepted),
            "frozen take",
        )
    writes = {w.event: w for w in frozen["writes"]}
    rows = []
    for m in matched:
        seq = m["source"]
        if not 3000 <= seq < 3063 or m["overwritten"]:
            continue
        first = seq + 1
        t = takes[first]
        w = writes[m["mcu_order"]]
        rid, accepted, buffered, read = ready[w.seq]
        callback, _, (did, decoded, begin, available) = calls[w.seq]
        pre, _, waiting, pending = before[first]
        require(
            w.seq == m["command"]
            and callback <= w.entry_us <= w.rx_us
            and frozen["chosen"].get(w.event) == takes[m["tick"]]
            and m["tick"] >= first
            and (did < pre) == (w.event < t.event)
            and (m["tick"] == first) == (did < pre),
            "registration order",
        )
        phase = "taken" if did < pre else "waiting" if rid < pre else "not_ready"
        if phase == "waiting":
            require(
                buffered == waiting == available == 98
                and not pending
                and begin >= t.take_us,
                "ambiguous waiting command",
            )
        rows.append(
            {
                "source": seq,
                "command": w.seq,
                "tick": m["tick"],
                "phase": phase,
                "before_bytes": waiting,
                "pending": pending,
                "read_us": read - t.take_us,
                "ready_us": accepted - t.take_us,
                "decode_start_us": begin - t.take_us,
                "decode_end_us": decoded - t.take_us,
                "callback_us": callback - t.take_us,
                "registered_us": w.rx_us - t.take_us,
            }
        )
    return rows


def review_lead(data, events, sent):
    """Check the simulated sequence jump and count actual sends across the boundary."""
    lead = data.get("dispatch_lead", 0)
    require(type(lead) is int and lead in (0, 1, 12), "dispatch lead")
    start = 2999 - lead
    seq = [tick[1] for tick in events["tick"]]
    jumps = [i for i, n in enumerate(seq) if n == start]
    require(len(jumps) == 1 and jumps[0] > 0, "dispatch start")
    i = jumps[0]
    previous = seq[i - 1]
    require(
        0 < previous < start - 1
        and seq[i : i + 3064 - start] == list(range(start, 3064))
        and events.get("dispatch_lead", []) == ([(lead, previous)] if lead else []),
        "dispatch continuity",
    )
    stamps = {t[1]: t[2] for t in events["tick"][i : i + 3064 - start]}
    early = [r for r in sent if start <= r.source < 3004]
    require(all(stamps[r.source] == r.sample_us for r in early), "dispatch source")
    return {
        "dispatch_lead": lead,
        "lead_sends": sum(r.source < 3000 for r in early),
        "initial_gate_waits": sum(r.source >= 3000 and r.gate > r.rx_ns for r in early),
    }
