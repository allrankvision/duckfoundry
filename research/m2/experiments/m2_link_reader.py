"""Review M2L1 while distinguishing acquired-lock counts from all attempts."""

import struct

if __package__:
    from . import m2_segment_reader as segments
else:
    import m2_segment_reader as segments

checked = segments.checked
require = segments.require
OFFSET, WORDS, MAGIC = 5346, 10, 0x4D324C31
STAMP = b"86dd7cb5757073b65c859bc45d920c33a5d7af84ea6d1cd87ba5aa41e50bee21"


def decode(words, marker, *, startup, link_ids):
    data = checked(words)
    pair = checked(link_ids)
    marker = checked(marker)
    require(
        len(marker) == 14
        and marker[0] == 0x4D324231
        and marker[5] != segments.window.MASK
        and marker[8] == 2999
        and marker[9] > 0
        and marker[10] in (1000000, 2000000)
        and marker[10:] == [marker[10], marker[10], 0, 0],
        "L1 marker",
    )
    require(
        len(data) == WORDS
        and data[0] == MAGIC
        and type(startup) is bytes
        and len(startup) == 16
        and len(set(startup)) > 1
        and struct.pack("<4I", *data[6:]) == startup,
        "L1 identity",
    )
    require(
        data[1] == marker[9]
        and data[2] == marker[5]
        and data[3:5] == pair
        and data[5] == 0,
        "L1 count or connection changed",
    )
    return {"lock_samples": data[1], "session": data[2], "hardware_clearance": False}


def read_frozen(span, *, binding, startup, link_ids, session, reconnects, raw, rt):
    tag = span.tag
    require(
        type(tag) is bytes
        and len(tag) == 16
        and any(tag)
        and type(binding) is bytes
        and type(startup) is bytes
        and binding == b"M2I2" + tag + STAMP + startup,
        "L1 binding",
    )
    marker = checked(span(3239, 14))
    segments.marker_check(marker, raw, rt, tag, session, reconnects)
    require(segments.window.decode(raw, rt)["session"] in (None, session), "L1 window session")
    words = checked(span(OFFSET, WORDS))
    require(
        words == checked(span(OFFSET, WORDS))
        and marker == checked(span(3239, 14))
        and span.tag == tag,
        "L1 unstable",
    )
    return {
        "words": tuple(words),
        "decoded": decode(words, marker, startup=startup, link_ids=link_ids),
    }
