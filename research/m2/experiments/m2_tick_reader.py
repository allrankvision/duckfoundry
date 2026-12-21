"""M2K1 and legacy 80-word tick replay. All timestamps are on the same 32-bit MCU clock."""

if __package__:
    from .m2_window_reader import MASK, checked, elapsed, require
else:
    from m2_window_reader import MASK, checked, elapsed, require

OFFSET, MAGIC, WORDS, FIRST, LENGTH = 4066, 0x4D324B31, 120, 3000, 2004
LEGACY = 0x4D325431
PERIOD = 10000
KEYS = ("diagnostic_us", "to_check_us", "tail_us", "total_us", "slack_us", "old_age_us")
SLOTS = KEYS + ("first_late", "first_expired", "aggregation_us", "remaining_us")


def decode(data):
    w = checked(data)
    legacy = w[:1] == [LEGACY]
    header, width, size, magic = (
        (8, 9, 80, LEGACY) if legacy else (10, 11, WORDS, MAGIC)
    )
    require(
        len(w) == size and w[:4] == [magic, size, FIRST, LENGTH] and w[7] == width,
        "wrong timing layout",
    )
    seen, late, expired = w[4:7]
    require(expired <= seen <= LENGTH and late <= LENGTH, "timing counts")
    by_seq = {}
    rows = {}
    for i, key in enumerate(SLOTS[:8] if legacy else SLOTS):
        r = w[header + width * i : header + width * (i + 1)]
        if 5 <= i <= 7 and not w[i - 1]:
            require(not any(r), "unexpected timing row")
            rows[key] = None
            continue
        seq, start, begin, end, check, finish, deadline, prior, source = r[:9]
        require(
            FIRST <= seq < FIRST + LENGTH and by_seq.setdefault(seq, r) == r,
            "timing row",
        )
        require(
            prior == int(seq >= FIRST + LENGTH - seen) and (prior or source == 0),
            "prior state",
        )
        diag = elapsed(begin, end)
        before = elapsed(start, check)
        tail = elapsed(check, finish)
        total = elapsed(start, finish)
        require(
            elapsed(start, begin) + diag + elapsed(end, check) == before
            and before + tail == total,
            "timing order",
        )
        slack = (deadline - finish) & MASK
        require(slack != 1 << 31, "ambiguous deadline")
        if slack > MASK // 2:
            slack -= MASK + 1
        rows[key] = {
            "seq": seq,
            "start_us": start,
            "diagnostic_us": diag,
            "to_check_us": before,
            "tail_us": tail,
            "total_us": total,
            "slack_us": slack,
            "old_age_us": elapsed(source, check) if prior else None,
        }
        if not legacy:
            stats, ready = r[9:]
            aggregation = elapsed(stats, finish)
            require(
                elapsed(check, stats) + aggregation == tail
                and elapsed(start, ready) == total + elapsed(finish, ready),
                "scheduler order",
            )
            skipped = 0 if slack > 0 else (-slack) // PERIOD + 1
            remaining = slack + skipped * PERIOD - elapsed(finish, ready)
            rows[key].update(
                aggregation_us=aggregation, remaining_us=remaining, skipped=skipped
            )
    if not legacy:
        no_sleep, crossed = w[8:10]
        require(no_sleep <= LENGTH and crossed <= late, "scheduler counts")
        retained = {r["seq"]: r for r in rows.values() if r}
        misses = sum(r["remaining_us"] <= 0 for r in retained.values())
        transitions = sum(
            r["slack_us"] <= 0 < r["slack_us"] + r["aggregation_us"]
            for r in retained.values()
        )
        known_late = sum(r["slack_us"] <= 0 for r in retained.values())
        require(
            bool(misses) == bool(no_sleep)
            and misses <= no_sleep <= LENGTH - len(retained) + misses
            and transitions <= crossed <= late - known_late + transitions,
            "scheduler evidence",
        )
    for key in KEYS + (() if legacy else SLOTS[8:]):
        values = [r for r in rows.values() if r and r[key] is not None]
        if values:
            sign = -1 if key in ("slack_us", "remaining_us") else 1
            require(
                rows[key] == max(values, key=lambda r: (sign * r[key], -r["seq"])),
                "inconsistent timing peak",
            )
    for name, n in (("first_late", late), ("first_expired", expired)):
        hits = {
            r["seq"]
            for r in rows.values()
            if r
            and (
                r["slack_us"] <= 0
                if name == "first_late"
                else (r["old_age_us"] or 0) >= 75000
            )
        }
        require(len(hits) <= n and bool(hits) == bool(n), "timing hit count")
        if hits:
            first = min(hits)
            require(
                rows[name]["seq"] == first
                and n
                <= FIRST
                + LENGTH
                - first
                - len({s for s in by_seq if s >= first and s not in hits}),
                "timing first hit",
            )
    return {
        "rows": rows,
        "seen": seen,
        "no_sleep": None if legacy else no_sleep,
        "crossed": None if legacy else crossed,
        "late": late,
        "expired": expired,
        "hardware_clearance": False,
    }


def read_spans(span):
    def read():
        raw = checked(span(OFFSET, 80))
        require(len(raw) == 80, "short timing prefix")
        if raw[0] == MAGIC:
            raw.extend(checked(span(OFFSET + 80, WORDS - 80)))
        return raw

    raw = read()
    require(raw == read(), "unstable timing block")
    return {"words": raw, "decoded": decode(raw), "eligible_for_acceptance": False}


def cross_check(report, incident, commands):
    early = {r.tick: r for r in commands["takes"]}
    tail = {r.seq: r for r in incident["rows"]}
    for row in report["rows"].values():
        if row is None:
            continue
        seq = row["seq"]
        if seq in early:
            require(row["start_us"] == early[seq].start_us, "M2C1 timing mismatch")
        if seq in tail:
            r = tail[seq]
            require(
                row["start_us"] == r.start
                and row["to_check_us"] == elapsed(r.start, r.check)
                and row["old_age_us"]
                == (elapsed(r.prior_source, r.check) if r.flags & 1 else None),
                "M2I1 timing mismatch",
            )
