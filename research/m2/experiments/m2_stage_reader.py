"""Host-only M2D1 frozen page and same-tick evidence validation."""

import itertools
import struct

if __package__:
    from .m2_page_reader import BODY, HEADER
    from .m2_window_reader import checked, elapsed, require
else:
    from m2_page_reader import BODY, HEADER
    from m2_window_reader import checked, elapsed, require

OFFSET = 5266
MAGIC = 0x4D324431
STAMP = b"49112d088203ade6ade6ac1dc88657d1187601240a9dff7732e267d73a380f8e"


def decode(data, *, tag, ordinal, boot, binding):
    require(
        type(tag) is bytes
        and len(tag) == 16
        and any(tag)
        and type(binding) is bytes
        and type(boot) is bytes
        and len(boot) == 16
        and len(set(boot)) > 1
        and len(STAMP) == 64
        and binding == b"M2I2" + tag + STAMP + boot,
        "binding",
    )
    require(
        type(ordinal) is int
        and 0 < ordinal < 2**32
        and len(data) == 192
        and data[:32] == HEADER.pack(b"M2P1", tag, ordinal, OFFSET, 40),
        "page",
    )
    return decode_words(BODY.unpack_from(data, 32), boot)


def decode_words(w, boot):
    w = checked(w)
    require(
        len(w) == 40 and type(boot) is bytes and len(boot) == 16 and len(set(boot)) > 1,
        "stage coverage",
    )
    magic, first, repeats, trigger, peak, peak_seq = w[:6]
    require(magic == MAGIC and struct.pack("<4I", *w[6:10]) == boot, "wrong boot")
    require(
        3000 <= first <= 5001 and 3000 <= peak_seq <= 5003 and peak < 2**31, "header"
    )
    if repeats:
        require(
            3001 <= trigger <= 5003
            and first == min(trigger - 1, 5001)
            and repeats <= 5004 - trigger,
            "trigger",
        )
    else:
        require(not trigger and first == 5001, "tail")
    rows, observed = stage_rows(w, first, trigger)
    require(observed <= repeats, "repeat count")
    return {
        "rows": rows,
        "repeats": repeats,
        "peak_record_us": peak,
        "peak_seq": peak_seq,
        "hardware_clearance": False,
    }


def stage_rows(w, first, trigger=None):
    observed = 0
    rows = []
    for i in range(3):
        seq = first + i
        off, sent, end, query, read, sample, imu, lock, locked, check = w[
            10 + i * 10 : 20 + i * 10
        ]
        points = [off, sent, end, query, read, sample, lock, locked, check]
        lengths = [elapsed(a, b) for a, b in itertools.pairwise(points)]
        require(sum(lengths) == elapsed(off, check), "order")
        if i:
            elapsed(rows[-1]["check_us"], off)
            gap = elapsed(rows[-1]["imu_us"], imu)
            observed += int(gap == 0)
            require(
                trigger is None or seq > trigger > 0 or (gap == 0) == (seq == trigger),
                "repeat mismatch",
            )
        rows.append(
            {
                "seq": seq,
                "imu_us": imu,
                "check_us": check,
                "age_us": elapsed(imu, sample),
                "off_write_us": lengths[0],
                "off_flush_us": lengths[1],
                "prepare_and_query_us": lengths[2],
                "query_flush_and_counter_us": lengths[3],
                "receive_and_sample_us": lengths[4],
                "packet_us": lengths[5],
                "lock_us": lengths[6],
                "snapshot_and_check_us": lengths[7],
            }
        )
    return rows, observed


def read_frozen(span, *, binding, boot, session, reconnects):
    """Read twice via existing Pages. One startup and connection only."""

    tag = span.tag
    checked([session, reconnects])
    require(
        type(tag) is bytes
        and len(tag) == 16
        and any(tag)
        and type(binding) is bytes
        and type(boot) is bytes
        and len(boot) == 16
        and len(set(boot)) > 1
        and binding == b"M2I2" + tag + STAMP + boot,
        "binding",
    )

    def marker():
        m = checked(span(3239, 14))
        require(
            len(m) == 14
            and m[0] == 0x4D324231
            and struct.pack("<4I", *m[1:5]) == tag
            and m[5:7] == [session, reconnects]
            and m[8] == 2999
            and m[9] > 0
            and m[10] in (1000000, 2000000)
            and m[10:] == [m[10], m[10], 0, 0],
            "capture generation",
        )
        return m

    first = marker()
    words = checked(span(OFFSET, 40))
    require(
        len(words) == 40
        and words == checked(span(OFFSET, 40))
        and first == marker()
        and span.tag == tag,
        "unstable timing",
    )
    return decode_words(words, boot)


def joint(words, boot, incident, timing):
    report = decode_words(words, boot)
    require(timing["no_sleep"] is not None, "missing schedule timing")
    retained = {r.seq: r for r in incident["rows"]}
    peaks = {r["seq"]: r for r in timing["rows"].values() if r}
    overlaps = []
    for i, row in enumerate(report["rows"]):
        seq = row["seq"]
        off, _, end, _, _, sample, _, _, _, check = words[10 + i * 10 : 20 + i * 10]
        if seq in retained:
            r = retained[seq]
            require(
                (off, end, sample, check)
                == (r.off_begin, r.off_end, r.sample, r.check),
                "stage/incident mismatch",
            )
        if seq in peaks:
            r = peaks[seq]
            require(
                elapsed(r["start_us"], check) == r["to_check_us"]
                and elapsed(r["start_us"], off) <= r["to_check_us"],
                "stage/scheduler mismatch",
            )
        if seq in retained or seq in peaks:
            overlaps.append(seq)
    report["cross_checked_ticks"] = overlaps
    return report
