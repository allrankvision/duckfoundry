"""Join frozen DISARM M2G2 attempts to a single, lossless connection prefix."""

import struct

if __package__:
    from . import m2_ack_path
    from . import m2_retry_board_reader as gates
else:
    import m2_ack_path
    import m2_retry_board_reader as gates

window = gates.window
require, checked = window.require, window.checked
OFFSET, MAGIC, HEADER, WIDTH = 4202, 0x4D324732, 8, 11
STAMP = b"755ca6cac0203e6914ced2dffae342f0f4b705b8695f09073725a3772d76c5d8"


def length(header):
    require(
        len(header) == HEADER
        and header[:3] == [MAGIC, WIDTH, window.CAPACITY]
        and header[3] <= window.CAPACITY,
        "M2G2 header",
    )
    return HEADER + WIDTH * header[3]


def decode(words, raw, rt, *, startup, link_ids, session):
    data = checked(words)
    require(len(data) == length(data[:HEADER]), "M2G2 coverage")
    pair = checked(link_ids)
    require(
        len(pair) == 2 and checked([session])[0] != window.MASK, "connection identity"
    )
    legacy = [gates.MAGIC, gates.WIDTH, *data[2:HEADER]]
    offsets = range(HEADER, len(data), WIDTH)
    for pos in offsets:
        legacy.extend(data[pos : pos + gates.WIDTH])
    rows = gates.decode(legacy, raw, rt, startup=startup)
    previous = (0, 0, 0)
    for row, pos in zip(rows, offsets, strict=True):
        require(row["expected_session"] == session, "wrong session")
        extra = data[pos + gates.WIDTH : pos + WIDTH]
        state = row["snapshot"]
        if state is None:
            require(not any(extra), "unwitnessed connection")
            continue
        local, peer, total, nxt = extra
        ack = state["acknowledged"]
        sent = state["sent"]
        require([local, peer] == pair, "different link")
        require(
            not state["retransmits"]
            and total == ack + state["queued"]
            and nxt == total % 256,
            "segment accounting",
        )
        now = (ack, ack + sent, total)
        require(all(a <= b for a, b in zip(previous, now)), "segment regression")
        previous = now
        row.update(allocated=total, oldest_sent=ack + 1 if sent else None)
    return rows


def marker_check(marker, raw, rt, tag, session, reconnects):
    # Only attempts reaching the transport lock sample the line rate.
    window_data = window.decode(raw, rt)
    missed = sum(row["reason"] in (1, 2) for row in window_data["attempts"])
    checked([session, reconnects])
    require(
        len(marker) == 14
        and marker[0] == 0x4D324231
        and struct.pack("<4I", *marker[1:5]) == tag
        and marker[5:7] == [session, reconnects]
        and marker[8] == 2999
        and marker[9] > 0
        and marker[9] + missed == window_data["calls"]
        and marker[10] in (1000000, 2000000)
        and marker[10:] == [marker[10]] * 2 + [0, 0],
        "capture generation",
    )


def read_frozen(span, *, binding, startup, link_ids, session, reconnects):
    """Caller supplies independent startup and link observations via bound pages."""
    tag = span.tag
    require(
        type(tag) is bytes
        and len(tag) == 16
        and any(tag)
        and type(startup) is bytes
        and type(binding) is bytes
        and binding == b"M2I2" + tag + STAMP + startup,
        "wrong binding",
    )

    def read():
        return (
            checked(span(3239, 14)),
            window.read_twice(span, OFFSET, HEADER, length, "M2G2"),
            window.read_twice(
                span, window.OFFSET, window.HEADER, window.length, "M2W1"
            ),
            checked(span(135, 142)),
        )

    marker, data, raw, rt = first = read()
    require(first == read() and span.tag == tag, "unstable segment evidence")
    marker_check(marker, raw, rt, tag, session, reconnects)
    return decode(data, raw, rt, startup=startup, link_ids=link_ids, session=session)


def match(rows, path, epoch):
    timeline = path["segments"]
    waiting = {(a["seq"], a["attempt"]): a for a in path["waiting"]}
    for row in rows:
        state = row["snapshot"]
        if state is None:
            continue
        n = state["acknowledged"]
        require(n + state["sent"] <= len(timeline), "missing peer segments")
        if n:
            last = timeline[n - 1]
            require(
                last["segment"] == last["ack_through"] == n, "partial cumulative ACK"
            )
            require(
                last["applied_ns"] - epoch < (row["ack_processed_us"] + 1) * 1000,
                "premature ACK",
            )
        if n < len(timeline):
            require(
                timeline[n]["applied_ns"] - epoch >= state["locked_us"] * 1000,
                "stale segment count",
            )
        if not row["channel"] and row["reason"]:
            other = waiting[row["seq"], row["index"]]
            require(row["oldest_sent"] == other.get("segment"), "wrong waiting segment")


def review(files, blocks, events, path, *, startup=None):
    (pair,) = m2_ack_path.records(files["router.log"], {"linkids"})["linkids"]
    ((_, epoch),) = m2_ack_path.records(files["mcu.csv.ack"], {"applied_count"})[
        "applied_count"
    ]
    marker = blocks[3]
    # Historical host fixtures use the tag as a sentinel only.
    tag = struct.pack("<4I", *marker[1:5])
    require({r[2] for r in events["registered"]} == {marker[6]}, "reconnect")
    marker_check(marker, blocks[1], blocks[0], tag, marker[5], marker[6])
    blob = files["board.bin.segments"]
    require(len(blob) % 4 == 0, "unaligned segments")
    rows = decode(
        struct.unpack(f"<{len(blob) // 4}I", blob),
        blocks[1],
        blocks[0],
        startup=tag if startup is None else startup,
        link_ids=pair,
        session=marker[5],
    )
    match(rows, path, epoch)
    return rows
