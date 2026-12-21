"""Offline review of a frozen M2R1 page, using M2I1 + M2W1 refusal evidence."""

import struct

if __package__:
    from .m2_stage_reader import checked, elapsed, require, stage_rows
else:
    from m2_stage_reader import checked, elapsed, require, stage_rows

OFFSET = 5306
STAMP = b"50adfb16b6b7bca70e9b6f25ea51fadb13914b1923425c0571b291d696535910"


def review(words, boot, incident, *, stages=None):
    w = checked(words)
    require(
        len(w) == 40 and type(boot) is bytes and len(boot) == 16 and len(set(boot)) > 1,
        "R1 page",
    )
    magic, first, target, last, final, depth = w[:6]
    require(magic == 0x4D325231 and struct.pack("<4I", *w[6:10]) == boot, "R1 identity")
    require(
        depth == 8
        and 3002 <= last <= final == incident["final_tick"]
        and target == (incident["first_refusal"] or 0),
        "R1 evidence",
    )
    require(
        (not target and last == final)
        or (3000 <= target <= last and (last == final or target < last)),
        "R1 cutoff",
    )
    start = max(3000, target - 1)
    status = "covered"
    if not target:
        status = "no_refusal"
    elif last - start >= depth:
        status = "overwritten"
    elif start + 2 > last:
        status = "incomplete"
    if status != "covered":
        require(not first and not any(w[10:]), "R1 unavailable")
        rows = []
    else:
        require(first == start, "R1 tick")
        rows, _ = stage_rows(w, first)
        retained = {r.seq: r for r in incident["rows"]}
        for i, row in enumerate(rows):
            if stages is not None:
                j = row["seq"] - stages[1]
                if 0 <= j < 3:
                    require(
                        tuple(w[10 + 10 * i : 20 + 10 * i])
                        == tuple(stages[10 + 10 * j : 20 + 10 * j]),
                        "R1 stage mismatch",
                    )
            r = retained.get(row["seq"])
            if r:
                off, _, end, _, _, sample, _, _, _, check = w[10 + 10 * i : 20 + 10 * i]
                require(
                    (off, end, sample, check)
                    == (r.off_begin, r.off_end, r.sample, r.check),
                    "R1 incident",
                )
    return {
        "status": status,
        "refusal": target or None,
        "rows": rows,
        "hardware_clearance": False,
    }


def joint(words, boot, incident, stages, attempts):
    """Use MCU micros only. The send return precedes final gate evaluation."""
    report = review(words, boot, incident, stages=stages)
    if report["status"] != "covered":
        return report
    target = report["refusal"]
    sends = [a for a in attempts if a["seq"] == target and a["channel"] == 0]
    require(sends and sends[-1]["reason"], "R1 missing final refusal")
    tick = next(r for r in report["rows"] if r["seq"] == target)
    start = sends[0]["start_us"]
    end = sends[-1]["returned_us"]
    wait = elapsed(tick["check_us"], start)
    duration = elapsed(start, end)
    require(wait + duration == elapsed(tick["check_us"], end), "R1 send order")
    report["send"] = {
        "attempts": len(sends),
        "writable_bytes": [
            a["snapshot"]["writable"] if a["snapshot"] else None for a in sends
        ],
        "final_reason": sends[-1]["reason"],
        "check_to_attempt_us": wait,
        "first_attempt_to_last_return_us": duration,
    }
    return report


def read_frozen(span, *, binding, boot, incident, session, reconnects):
    """Read via a bound Pages instance and bracket both copies with M2B1."""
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
        "R1 binding",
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
            "R1 generation",
        )
        return m

    before = marker()
    words = checked(span(OFFSET, 40))
    require(
        words == checked(span(OFFSET, 40)) and before == marker() and span.tag == tag,
        "R1 unstable",
    )
    return {"words": tuple(words), "decoded": review(words, boot, incident)}
