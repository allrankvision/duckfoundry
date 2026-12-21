"""Read M2V1 twice via caller-provided, run-bound frozen pages. No I/O here."""

if __package__:
    from .m2_window_reader import checked, require
else:
    from m2_window_reader import checked, require

OFFSET = 3981
MAGIC, WORDS, FIRST, LENGTH = 0x4D325631, 85, 3000, 2004
ALL = 32767


def masks(a, b, c):
    fields = (a & 65535, a >> 16, b & 65535, b >> 16, c)
    require(max(fields) <= ALL, "reserved bits")
    return fields


def inside(seq):
    return FIRST <= seq < FIRST + LENGTH


def decode(data):
    w = checked(data)
    require(
        len(w) == WORDS and w[:4] == [MAGIC, WORDS, FIRST, LENGTH],
        "wrong voltage block",
    )
    missing, ambiguous, alarm, invalid, outside = masks(*w[4:7])
    axes = []
    for i in range(15):
        n, lo, hi, values = w[7 + 4 * i : 11 + 4 * i]
        low, high = values & 255, values >> 8
        bit = 1 << i
        require(
            n <= LENGTH and (n < LENGTH) == bool((missing | ambiguous | invalid) & bit),
            "axis coverage",
        )
        if n:
            require(
                inside(lo)
                and inside(hi)
                and 0 < low <= high < 255
                and ((low == high) == (lo == hi))
                and (n > 1 or low == high),
                "axis range",
            )
        else:
            require(not (lo or hi or values), "empty axis")
        require(
            bool(outside & bit) == bool(n and (low < 75 or high > 86)),
            "excursion mismatch",
        )
        axes.append({"count": n, "low": low, "high": high, "low_at": lo, "high_at": hi})
    events = {}
    for j, kind in enumerate(("quality", "excursion")):
        part = w[67 + 9 * j : 76 + 9 * j]
        n, seq = part[:2]
        flags = (missing | ambiguous | alarm | invalid) if not j else outside
        require(n <= LENGTH and bool(n) == bool(flags), "incident count")
        if not n:
            require(not any(part), "unexpected incident")
            events[kind] = None
            continue
        seen, dup, err, bad, limits = masks(*part[2:5])
        require(
            inside(seq) and seq + n <= FIRST + LENGTH and not part[-1] >> 24,
            "incident bounds",
        )
        values = list(b"".join(x.to_bytes(4, "little") for x in part[5:]))[:15]
        usable = seen & ~(dup | bad)
        require(
            not (
                (ALL ^ seen) & ~missing
                or dup & ~ambiguous
                or err & ~alarm
                or bad & ~invalid
                or (limits & usable) & ~outside
            ),
            "incident flags",
        )
        require(
            (limits & usable) if j else (seen != ALL or dup or err or bad),
            "incident type",
        )
        for i, v in enumerate(values):
            bit = 1 << i
            if not seen & bit:
                require(v == 0, "unobserved byte")
            elif v in (0, 255):
                require(bad & bit, "invalid byte")
            require(
                bool(limits & bit) == (v not in (0, 255) and not 75 <= v <= 86),
                "incident voltage",
            )
            a = axes[i]
            if usable & bit:
                require(
                    a["low"] <= v <= a["high"] and a["count"] > 0, "outside extrema"
                )
            for key in ("low", "high"):
                if seq == a[key + "_at"]:
                    require(usable & bit and v == a[key], "wrong extremum")
        events[kind] = {"count": n, "first": seq, "masks": part[2:5], "deciV": values}
    quality, excursion = events["quality"], events["excursion"]
    missed = max(LENGTH - a["count"] for a in axes)
    require(
        not missed or (quality and quality["count"] >= missed), "too few bad windows"
    )
    if quality and excursion and quality["first"] == excursion["first"]:
        require(w[69:76] == w[78:85], "contradictory same-tick evidence")
    for a in axes:
        if not a["count"]:
            continue
        if a["low"] == a["high"]:
            require(a["low_at"] <= FIRST + LENGTH - a["count"], "late first extremum")
        for k in ("low", "high"):
            if not 75 <= a[k] <= 86:
                require(
                    excursion and a[k + "_at"] >= excursion["first"],
                    "late first excursion",
                )
    return dict(
        first=FIRST,
        last=FIRST + LENGTH - 1,
        axes=axes,
        missing=missing,
        ambiguous=ambiguous,
        alarm=alarm,
        invalid=invalid,
        outside=outside,
        **events,
        hardware_clearance=False,
    )


def read_spans(pages):
    first = checked(pages(OFFSET, WORDS))
    require(first == checked(pages(OFFSET, WORDS)), "unstable voltage block")
    return {"words": first, "decoded": decode(first), "eligible_for_acceptance": False}


def read_frozen(pages):
    return read_spans(pages)["decoded"]
