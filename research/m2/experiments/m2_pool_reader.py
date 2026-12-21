"""Offline M2W4 diagnostic only. No capture can grant acceptance.

The two lanes contain prefixes of *exception groups*. M2Q1 counts all
reports, including ordinary successes. M2B1 counts transport observations,
excluding lock failures. Neither contains the omitted attempt snapshots.
The caller still needs to compare the M2B1 tag to its independent binding.
"""

import struct

if __package__:
    from . import m2_window_reader as window
else:
    import m2_window_reader as window

MAGIC = 0x4D325734
OFFSET, HEADER, WIDTH, CAPACITY = 277, 8, 18, 96
WORDS = HEADER + WIDTH * CAPACITY
require = window.require


def _order(row):
    return row[0], row[1] & 255, (row[1] >> 8) & 255


def _rows(w):
    require(
        len(w) == WORDS and w[0] == MAGIC and not w[1] >> 16,
        "M2W4 length, magic or unfinished group",
    )
    p, a = w[1] & 255, w[1] >> 8
    gap = CAPACITY - p - a
    require(
        gap >= 0 and not any(w[HEADER + p * WIDTH : WORDS - a * WIDTH]),
        "M2W4 overlap or padding",
    )
    rows = []
    for lane, slots in enumerate((range(p), range(CAPACITY - 1, CAPACITY - a - 1, -1))):
        last = None
        for slot in slots:
            start = HEADER + WIDTH * slot
            row = w[start : start + WIDTH]
            key = _order(row)
            require(
                bool(key[1]) == bool(lane) and (last is None or key > last),
                "M2W4 lane or order",
            )
            last = key
            rows.append(row)
        lost, groups, seq = w[2 + lane], w[4 + lane], w[6 + lane]
        if not groups:
            require(not lost and not seq, "unexpected omission")
            continue
        require(
            groups <= lost <= groups * 4 and seq >= 3000 and gap < 4, "invalid omission"
        )
        if lane == 0:
            # Before the primary group rolls back it has already evicted
            # every auxiliary group that would overlap its provisional rows.
            require(not a and lost >= groups + gap, "primary overflow boundary")
        elif not w[4]:
            require(lost >= groups + gap, "auxiliary overflow boundary")
        if last:
            require(
                seq > last[0] or (lane and seq == last[0] and last[1] < 12),
                "omission before retained prefix",
            )
    return sorted(rows, key=_order)


def _groups(rows, rt, session):
    groups = []
    previous = end = None
    for r in rows:
        seq, ch, i = _order(r)
        reason = r[1] >> 16
        require(
            seq >= 3000 and ch < 13 and r[2] == session and reason in (0, 1, 2, 3, 5),
            "attempt identity",
        )
        if end is not None:
            window.elapsed(end, r[3])
        window.elapsed(r[3], r[4])
        end = r[4]
        if i == 1:
            require(reason, "ordinary success")
            if groups:
                last = groups[-1][-1]
                require(
                    seq != last["seq"] or last["channel"] or not last["reason"],
                    "auxiliary after primary rejection",
                )
            groups.append([])
        else:
            require(
                groups
                and i == len(groups[-1]) + 1
                and i <= (4 if ch in (0, 2, 6) else 3),
                "retry index",
            )
            prior = groups[-1][-1]
            require(
                (seq, ch) == (prior["seq"], prior["channel"])
                and prior["reason"] in ((3,) if ch else (1, 2, 3)),
                "illegal retry",
            )
            budget = 3400 if not ch else 4200 if ch in (2, 6) else 2700
            require(
                window.elapsed(groups[-1][0]["start_us"], prior["returned_us"])
                < budget,
                "retry deadline",
            )
        snap = window.snapshot(r, previous, rt[8])
        if snap:
            require(
                all(
                    not x["snapshot"] or x["snapshot"]["size"] == snap["size"]
                    for x in groups[-1]
                ),
                "size drift",
            )
            previous = snap
        groups[-1].append(
            {
                "seq": seq,
                "channel": ch,
                "index": i,
                "reason": reason,
                "expected_session": session,
                "start_us": r[3],
                "returned_us": end,
                "snapshot": snap,
            }
        )
        require(
            window.elapsed(groups[-1][0]["start_us"], end) <= rt[10],
            "attempt exceeds maximum cost",
        )
    return groups


def _totals(w, rt, groups):
    calls = failures = losses = 0
    omitted = [0, 0]
    missing = [0, 0]
    residual = []
    for ch in range(13):
        pos = 13 + 5 * ch
        count, ok, retries, blocked, recovered = rt[pos : pos + 5]
        kept = [g for g in groups if g[0]["channel"] == ch]
        wins = sum(not g[-1]["reason"] for g in kept)
        sparse = count - ok + recovered
        if not ch:
            require(sparse == rt[11], "primary exception total")
        else:
            require(count <= rt[14], "auxiliary report count")
        n = sparse - len(kept)
        recovered_left = recovered - wins
        retry_left = retries - sum(len(g) - 1 for g in kept)
        blocked_left = blocked - sum(g[0]["reason"] == 3 for g in kept)
        require(
            sparse <= count
            and 0 <= recovered_left <= n
            and 0 <= blocked_left <= n
            and (not ch or recovered_left <= blocked_left)
            and recovered_left
            <= retry_left
            <= (n * 3 if not ch else blocked_left * (3 if ch in (2, 6) else 2)),
            f"M2Q1 channel {ch} inconsistent with retained attempts",
        )
        lane = int(bool(ch))
        omitted[lane] += n + retry_left
        missing[lane] += n
        residual.append((n - recovered_left, recovered_left, retry_left, blocked_left))
        calls += count + retries
        failures += count - ok + retries
        losses += count - ok
    require(
        omitted == w[2:4] and missing == w[4:6] and losses == rt[12],
        "M2W4 omission totals",
    )
    require(
        0 < calls <= window.MASK and (rt[8] or calls == failures), "M2Q1 geometry/calls"
    )
    return calls, failures, residual


def _events(w, rt, groups, residual):
    primary = [g for g in groups if not g[0]["channel"]]
    # Primary overflow requires >=93 retained rows, hence >=24 groups.
    window.check_events(rt, 78, 12, primary)
    retained = {(g[0]["seq"], g[0]["channel"]): g for g in groups}
    lost = {key for key, g in retained.items() if g[-1]["reason"]}
    minimum = maximum = 0
    if w[7]:
        require((w[7], 0) not in lost, "auxiliary omission after primary loss")
        if any(g[0]["seq"] == w[7] and g[0]["channel"] for g in groups):
            last = max(g[0]["channel"] for g in groups if g[0]["seq"] == w[7])
            require(
                any(a + b for a, b, _, _ in residual[last + 1 :]),
                "no later auxiliary channel",
            )
    seen = set()
    first_missing = [None, None]
    prior = None
    for i in range(4):
        pos = 126 + 4 * i
        seq, tag, rooms, timing = rt[pos : pos + 4]
        if i >= rt[12]:
            require(not any((seq, tag, rooms, timing)), "spurious loss")
            continue
        ch, n, first, last = tag & 255, (tag >> 8) & 255, (tag >> 16) & 255, tag >> 24
        key = (seq, ch)
        require(ch < 13 and (prior is None or prior < key), "loss order")
        prior = key
        if key in retained:
            require(key in lost, "loss on recovered group")
            window.check_events(rt, pos, 1, [retained[key]])
            seen.add(key)
            continue
        # A final loss can be in a lane whose details were omitted. Validate
        # its M2Q1 endpoints without manufacturing the intermediate attempts.
        lane = int(bool(ch))
        left, rescues, retries, blocked = residual[ch]
        require(
            left
            and seq >= w[6 + lane]
            and 1 <= n <= (4 if ch in (0, 2, 6) else 3)
            and first in (1, 2, 3, 5)
            and last in (1, 2, 3, 5)
            and (first == last if n == 1 else first in ((3,) if ch else (1, 2, 3)))
            and (n > 1 or rooms & 65535 == rooms >> 16)
            and timing >> 16 <= rt[10],
            "omitted loss metadata",
        )
        size = timing & 65535
        for why, space in ((first, rooms & 65535), (last, rooms >> 16)):
            if why not in (1, 2):
                payload = rt[8] & 65535
                require(
                    payload
                    and space % payload == 0
                    and space <= payload * (rt[8] >> 16),
                    "omitted loss geometry",
                )
            require(
                (
                    space == 65535
                    if why in (1, 2)
                    else space < size
                    if why == 3
                    else 0 < size <= space < 65535
                ),
                "omitted loss room",
            )
        first_missing[lane] = first_missing[lane] or seq
        endpoints = [first, last] if n > 1 else [first]
        locks = sum(why in (1, 2) for why in endpoints)
        # Missing interior primary attempts can include lock failures.
        # A zero packet size means no transport observation in this group.
        minimum += locks if size else n
        maximum += locks + (0 if ch else max(0, n - 2))
        left -= 1
        retries -= n - 1
        blocked -= first == 3
        require(
            0 <= blocked <= left + rescues
            and (not ch or rescues <= blocked)
            and rescues
            <= retries
            <= (
                (left + rescues) * 3 if not ch else blocked * (3 if ch in (2, 6) else 2)
            ),
            "omitted loss counts",
        )
        residual[ch] = (left, rescues, retries, blocked)
    require(all(prior and k > prior for k in lost - seen), "missing earlier loss")
    for lane, counts in enumerate((residual[:1], residual[1:])):
        if first_missing[lane] and not any(x[1] for x in counts):
            require(first_missing[lane] == w[6 + lane], "wrong first omitted loss")
        for left, rescues, retries, blocked in counts:
            # Every auxiliary retry follows a failed capacity check.
            maximum += (
                left - max(0, blocked - retries) if lane else left + retries - blocked
            )
    return minimum, maximum


def decode(words, rt, marker):
    """Validate one frozen M2W4, M2Q1, M2B1 set. Never infer missing rows."""
    if __package__:
        from .m2_capture_reader import RATES
    else:
        from m2_capture_reader import RATES
    w, rt, m = map(window.checked, (words, rt, marker))
    require(
        len(rt) == 142
        and rt[0] == 0x4D325131
        and not rt[9]
        and (not rt[8] or (1 <= rt[8] >> 16 <= 4 and 1 <= rt[8] & 65535 <= 256)),
        "M2Q1 header",
    )
    require(
        len(m) == 14
        and m[0] == 0x4D324231
        and any(m[1:5])
        and m[5] != window.MASK
        and m[8] == 2999
        and m[9]
        and m[10] == m[11]
        and m[10] in RATES
        and not any(m[12:]),
        "M2B1 marker",
    )
    rows = _rows(w)
    groups = _groups(rows, rt, m[5])
    attempts = [a for g in groups for a in g]
    calls, failures, residual = _totals(w, rt, groups)
    missing_locks = calls - m[9] - sum(a["reason"] in (1, 2) for a in attempts)

    complete = not any(w[2:4])
    if complete:
        require(not missing_locks, "M2B1 transport observations")
        legacy = [0x4D325731, 96, 18, calls, failures, len(rows), 0, 0]
        legacy.extend(x for row in rows for x in row)
        attempts = window.decode(legacy, rt)["attempts"]
    else:
        minimum, maximum = _events(w, rt, groups, residual)
        require(
            minimum <= missing_locks <= maximum, "M2B1 omitted transport observations"
        )
    return {
        "eligible_for_acceptance": False,
        "complete_details": complete,
        "primary_complete": not w[2],
        "aux_complete": not w[3],
        "omitted_rows": w[2:4],
        "omitted_groups": w[4:6],
        "first_omitted_seq": w[6:8],
        "calls": calls,
        "failures": failures,
        "session": m[5],
        "link_baud": m[10],
        "tag": struct.pack("<4I", *m[1:5]).hex(),
        "attempts": attempts,
    }
