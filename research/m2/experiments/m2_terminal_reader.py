"""Offline M2Z1/M2Z2 observation. Never certify origin from a source-zero sequence."""

if __package__:
    from .m2_page_reader import BODY, HEADER, SIZE
    from .m2_window_reader import MASK, checked, require
else:
    from m2_page_reader import BODY, HEADER, SIZE
    from m2_window_reader import MASK, checked, require

OFFSET, WORDS, MAGIC = 4186, 12, 0x4D325A31
STAMP = b"bbf52cb64780f5cd9f0884480754c40fb6ef58690f8dc4f3176581602950ee49"


BOOT_STAMP = b"e3198543814f890fa16ca69c946abd88dee060b555ee9f9a3bcbee0895666d7f"


def validate(
    *,
    binding,
    tag,
    ordinal,
    session,
    reconnects,
    command,
    startup=None,
    retry_board=False,
    segment_board=False,
    with_stages=False,
):
    if __package__:
        from . import m2_readout as readout
    else:
        import m2_readout as readout
    require(
        readout.valid_stages(with_stages)
        and (not with_stages or segment_board is True)
        and type(retry_board) is bool
        and type(segment_board) is bool
        and not (retry_board and segment_board)
        and (not (retry_board or segment_board) or startup is not None),
        "invalid retry variant",
    )
    boot_stamp = BOOT_STAMP
    if segment_board:
        boot_stamp = readout.stage_source(with_stages)
    elif retry_board:
        if __package__:
            from .m2_retry_board_reader import STAMP as boot_stamp
        else:
            from m2_retry_board_reader import STAMP as boot_stamp
    checked((ordinal, session, reconnects, command))
    if startup is not None:
        require(
            type(startup) is bytes and len(startup) == 16 and len(set(startup)) > 1,
            "invalid MCU startup sample",
        )
    require(
        type(tag) is bytes
        and len(tag) == 16
        and any(tag)
        and type(binding) is bytes
        and binding
        == (
            b"M2I1" + tag + STAMP
            if startup is None
            else b"M2I2" + tag + boot_stamp + startup
        )
        and session != MASK
        and ordinal,
        "unbound capture",
    )


def review(
    reply,
    *,
    binding,
    tag,
    ordinal,
    session,
    reconnects,
    command,
    startup=None,
    retry_board=False,
    segment_board=False,
    with_stages=False,
):
    validate(
        binding=binding,
        tag=tag,
        ordinal=ordinal,
        session=session,
        reconnects=reconnects,
        command=command,
        startup=startup,
        retry_board=retry_board,
        segment_board=segment_board,
        with_stages=with_stages,
    )
    return _decode_page(reply, tag, ordinal, session, reconnects, command, startup)


def _decode_page(reply, tag, ordinal, session, reconnects, command, startup):
    """Payload only. The caller must first verify the variant's own binding."""
    count = WORDS if startup is None else 16
    require(
        type(reply) is bytes
        and len(reply) == SIZE
        and reply[: HEADER.size] == HEADER.pack(b"M2P1", tag, ordinal, OFFSET, count),
        "wrong page",
    )
    words = BODY.unpack_from(reply, HEADER.size)
    magic, flags, seq, link, resets, rx, tick, pick, batch, adopt, size = words[:11]
    require(
        magic == (MAGIC if startup is None else 0x4D325A32)
        and size == count
        and not words[11]
        and (startup is None or reply[HEADER.size + 48 : HEADER.size + 64] == startup)
        and not any(words[count:])
        and (seq, link, resets) == (command, session, reconnects),
        "wrong terminal record",
    )
    require(flags in (1, 3, 7, 25, 57, 19, 51, 23, 55), "invalid flags")
    selected = bool(flags & 2)
    taken = bool(flags & 4)
    require(
        (selected and tick >= 3000 and batch > 0)
        or (not selected and not (tick or batch or pick)),
        "selection",
    )
    require(taken or not adopt, "unselected adoption")
    wait = (pick - rx) & MASK
    total = (adopt - rx) & MASK
    require(not selected or wait < 2**31, "pick order")
    require(not taken or wait <= total < 2**31, "adoption order")
    return {
        "startup_sample_matched": startup is not None,
        "observed_zero_source": seq,
        "selected": selected,
        "adopted": taken,
        "tick": tick if selected else None,
        "overwritten": bool(flags & 8),
        "later_command": bool(flags & 16),
        "repeated_zero": bool(flags & 32),
        "rx_to_pick_us": wait if selected else None,
        "rx_to_adoption_us": total if taken else None,
        "request_identity_verified": False,
        "physical_release_verified": False,
        "hardware_clearance": False,
    }


def replay_once(stream, *, deadline_ns, **expected):
    """Consume one private socketpair endpoint. No connection or controller API."""
    import select
    import socket
    import time

    import msgpack

    def remaining():
        left = deadline_ns - time.monotonic_ns()
        if left <= 0:
            raise TimeoutError("terminal replay deadline")
        return left / 1e9

    with stream:
        validate(**expected)
        require(type(deadline_ns) is int, "deadline")
        require(remaining() <= 1, "replay budget exceeds one second")
        require(
            stream.family == socket.AF_UNIX
            and stream.type == socket.SOCK_STREAM
            and not stream.getsockname()
            and not stream.getpeername(),
            "socketpair only",
        )
        require(not select.select([stream], [], [], 0)[0], "stale input")
        ordinal = expected["ordinal"]
        require(ordinal < MASK, "RPC id overflow")
        count = WORDS if expected.get("startup") is None else 16
        request = HEADER.pack(b"M2P1", expected["tag"], ordinal, OFFSET, count)
        # The preceding binding used id 1. No binding or command is sent here.
        wire = msgpack.packb(
            [0, ordinal + 1, "duck_m2_page", [request]], use_bin_type=True
        )
        stream.settimeout(remaining())
        stream.sendall(wire)
        parser = msgpack.Unpacker(
            raw=False,
            max_buffer_size=256,
            max_array_len=4,
            max_map_len=0,
            max_bin_len=SIZE,
            max_str_len=0,
        )
        total = 0
        while total < 256:
            stream.settimeout(remaining())
            chunk = stream.recv(256 - total)
            if not chunk:
                raise ConnectionError("incomplete terminal replay")
            total += len(chunk)
            parser.feed(chunk)
            try:
                packet = next(parser)
            except StopIteration:
                continue
            require(
                parser.tell() == total
                and type(packet) is list
                and len(packet) == 4
                and type(packet[0]) is int
                and type(packet[1]) is int
                and packet[:3] == [1, ordinal + 1, None],
                "terminal envelope",
            )
            result = review(packet[3], **expected)
            remaining()
            return result
        raise ValueError("oversized terminal replay")


def observation_ordinal(blocks, segments, timing, with_stages):
    rt, detail, consume, marker, ring, voltage = blocks

    def pages(n):
        return (n + 39) // 40

    # Binding uses RPC id 1. Three marker reads, two fixed block passes,
    # then for each variable block a header, tail and full second read.
    ordinal = (
        1
        + 3
        + (2 if with_stages else 0)
        + (2 if with_stages in ("rx", "budget", "first", "slot") else 0)
        + (2 if with_stages in ("budget", "first", "slot") else 0)
        + (2 if with_stages in ("first", "slot") else 0)
        + (2 if with_stages in ("refusal", "link", "query", "rx", "budget", "first", "slot") else 0)
        + (2 if with_stages in ("link", "query", "rx", "budget", "first", "slot") else 0)
        + 2 * sum(pages(len(b)) for b in (rt, voltage, timing))
    )
    for block, header in ((detail, 8), (consume, 10), (ring, 8), (segments, 8)):
        ordinal += 1 + pages(len(block) - header) + pages(len(block))
    return ordinal


def observation(
    reply,
    *,
    blocks,
    segments,
    timing,
    binding,
    tag,
    startup,
    command,
    with_stages=False,
):
    """Rebuild the next page ordinal from the actual preceding frozen blocks."""
    marker = blocks[3]
    ordinal = observation_ordinal(blocks, segments, timing, with_stages)
    args = {
        "binding": binding,
        "tag": tag,
        "ordinal": ordinal,
        "session": marker[5],
        "reconnects": marker[6],
        "command": command,
        "startup": startup,
        "segment_board": True,
        "with_stages": with_stages,
    }
    validate(**args)
    if type(reply) is bytes and reply == bytes(SIZE):
        return {
            "status": "no_snapshot",
            "request_identity_verified": False,
            "physical_release_verified": False,
            "hardware_clearance": False,
        }
    result = review(reply, **args)
    return {"status": "observed", **result}
