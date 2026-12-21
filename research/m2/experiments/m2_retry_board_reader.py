"""Offline decode of companion M2G1 + M2W1 + M2Q1. All times are MCU-local."""

import struct

if __package__:
    from . import m2_window_reader as window
else:
    import m2_window_reader as window

checked, elapsed, require = window.checked, window.elapsed, window.require

OFFSET, MAGIC, HEADER, WIDTH = 4202, 0x4D324731, 8, 7
STAMP = b"588e57fdac3e9234712146c4958f72059f37787444d19a30c1d9d0b2b784b07e"
NAMES = ("unknown", "before", "newer", "offline", "session", "budget", "again")


def length(header):
    require(
        len(header) == HEADER
        and header[:3] == [MAGIC, WIDTH, window.CAPACITY]
        and header[3] <= window.CAPACITY,
        "M2G1 header",
    )
    return HEADER + WIDTH * header[3]


def decode(words, raw, rt, *, startup):
    data = checked(words)
    attempts = window.decode(raw, rt)["attempts"]
    require(
        len(data) == length(data[:HEADER]) and data[3] == len(attempts), "M2G1 coverage"
    )
    require(
        type(startup) is bytes
        and len(startup) == 16
        and len(set(startup)) > 1
        and struct.pack("<4I", *data[4:8]) == startup,
        "wrong startup",
    )
    previous = None
    rows = []
    for i, a in enumerate(attempts):
        pos = HEADER + i * WIDTH
        seq, tag, since, ack, pre, post, flags = data[pos : pos + WIDTH]
        ch, n, reason = a["channel"], a["index"], a["reason"]
        require(
            seq == a["seq"] and tag == ch | (n << 8) | (reason << 16), "wrong attempt"
        )
        if n > 1:
            require(
                since == rows[-1]["since_us"]
                and elapsed(since, a["start_us"]) >= rows[-1]["post_us"],
                "retry clock",
            )
        elapsed(since, a["start_us"])
        returned = elapsed(since, a["returned_us"])
        state = a["snapshot"]
        progress = state and state["acknowledged"]
        if not progress:
            require(not ack, "missing ACK counter")
        else:
            elapsed(ack, state["locked_us"])
            if previous:
                count, stamp, locked = previous
                if count == progress:
                    require(ack == stamp, "stale ACK changed")
                else:
                    elapsed(locked, ack)
        if state:
            previous = (progress, ack, state["locked_us"])
        code = flags & 255
        newer, same = bool(flags & 256), bool(flags & 512)
        if not reason:
            require(not (flags or pre or post), "gate on successful retry")
        else:
            require(
                flags < 1024 and 1 <= code <= 6 and returned <= pre < 2**31,
                "invalid gate",
            )
            bulk = ch in (2, 6)
            budget = 3400 if not ch else 4200 if bulk else 2700
            retry = (
                not newer
                and same
                and pre < budget
                and n < (4 if not ch or bulk else 3)
                and reason in ((1, 2, 3) if not ch else (3,))
            )
            require(retry == (code != 1), "wrong first decision")
            if code in (5, 6):
                require(
                    pre <= post < 2**31 and (post < budget) == (code == 6),
                    "wrong budget",
                )
            else:
                require(not post, "unevaluated clock")
        more = i + 1 < len(attempts) and attempts[i + 1]["index"] > 1
        require(more == (code == 6), "inconsistent retry")
        rows.append(
            dict(
                **a,
                since_us=since,
                ack_processed_us=ack if progress else None,
                pre_us=pre if reason else None,
                post_us=post if code in (5, 6) else None,
                newer=newer if reason else None,
                same_session=same if reason else None,
                outcome=NAMES[code] if reason else "success",
            )
        )
    return rows


def read_frozen(span, *, binding, startup):
    """Read via a bound m2_page_reader.Pages, not arbitrary scalar lookups."""
    require(
        type(span.tag) is bytes
        and len(span.tag) == 16
        and any(span.tag)
        and type(binding) is bytes
        and type(startup) is bytes
        and len(startup) == 16
        and len(set(startup)) > 1
        and binding == b"M2I2" + span.tag + STAMP + startup,
        "wrong binding",
    )

    def read():
        return window.read_twice(span, OFFSET, HEADER, length, "M2G1")

    gates = read()
    raw = window.read_twice(span, window.OFFSET, window.HEADER, window.length, "M2W1")
    rt = checked(span(135, 142))
    require(
        rt == checked(span(135, 142)) and gates == read(), "unstable retry evidence"
    )
    return decode(gates, raw, rt, startup=startup)
