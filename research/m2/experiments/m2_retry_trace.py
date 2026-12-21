"""Instrument only the extracted host rtSend loop, never the source archive."""

from m2_window_trace import replace


def instrument(body):
    # Keep the original argument expressions and short-circuit order. In
    # particular, never read a clock or link again to explain an earlier test.
    start = body.index("        if(!m2rt::retry(")
    end = body.index("      } while(true);", start)
    gates = body[start:end]
    gates = replace(
        gates,
        "if(!m2rt::retry(",
        "auto& gate=m2retry::begin(bootReportSeq,channel,attempts,reason);\n        if(!gate.before(m2rt::retry(",
    )
    gates = replace(
        gates, "attempts,micros()-since,", "attempts,gate.preUs=micros()-since,"
    )
    gates = replace(
        gates,
        "k_sem_count_get(&reportReady),bridgeSessionReady() &&",
        "gate.newer=bool(k_sem_count_get(&reportReady)),gate.same=bridgeSessionReady() &&",
    )
    gates = replace(
        gates, "reportSession,bulk)) break;", "reportSession,bulk))) break;"
    )
    gates = replace(
        gates,
        "if(k_sem_count_get(&reportReady) || !bridgeSessionReady() ||",
        "if(gate.after((gate.next=bool(k_sem_count_get(&reportReady))) || (!bridgeSessionReady() && gate.offline()) ||",
    )
    gates = replace(
        gates,
        "Bridge.getLinkTransport()->session()!=reportSession ||",
        "(Bridge.getLinkTransport()->session()!=reportSession && gate.changed()) ||",
    )
    gates = replace(gates, "micros()-since>=", "gate.elapsed(micros()-since)>=")
    gates = replace(gates, "2700u))) break;", "2700u)))) break;")
    return replace(body, body[start:end], gates)


def review(events, trace):
    """Match every failed try in order, including auxiliary traffic and readout."""
    import csv
    from io import StringIO

    reader = csv.reader(StringIO(trace.decode("ascii")))
    if next(reader, None) != [
        "seq",
        "channel",
        "attempt",
        "reason",
        "pre_us",
        "newer",
        "same",
        "result",
        "post_us",
    ]:
        raise ValueError("retry header")
    rows = []
    expected = None
    for line in events.splitlines():
        if not line.startswith(b"try,"):
            continue
        fields = line.split(b",")
        if len(fields) != 16:
            raise ValueError("try format")
        seq, ch, n = map(int, fields[2:5])
        reason = int(fields[13])
        if (seq, ch, n) != (expected or (seq, ch, 1)):
            raise ValueError("retry sequence")
        expected = None
        if reason == 0:
            continue
        row = next(reader, [])
        if len(row) != 9 or tuple(map(int, row[:4])) != (seq, ch, n, reason):
            raise ValueError("retry coverage")
        pre, newer, same = map(int, row[4:7])
        if newer not in (0, 1) or same not in (0, 1) or not 0 <= pre < 2**32:
            raise ValueError("retry inputs")
        bulk = ch in (2, 6)
        budget = 3400 if not ch else 4200 if bulk else 2700
        attempts = 4 if not ch or bulk else 3
        retry = (
            not newer
            and same
            and (reason in (1, 2, 3) if not ch else reason == 3)
            and n < attempts
            and pre < budget
        )
        result = row[7]
        if not retry:
            valid = result == "before" and not row[8]
        elif not row[8]:
            valid = result in ("newer", "offline", "session")
        else:
            post = int(row[8])
            valid = pre <= post < 2**32 and result == (
                "budget" if post >= budget else "again"
            )
        if not valid:
            raise ValueError("retry decision")
        if result == "again":
            expected = (seq, ch, n + 1)
        rows.append((seq, ch, n, result))
    if expected or next(reader, None) is not None:
        raise ValueError("incomplete or extra retry")
    return rows
