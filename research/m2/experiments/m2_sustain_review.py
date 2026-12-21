"""Offline MCU evidence for verify_m2_stream --sustain. No device access.

check() raises ValueError for inconsistent evidence. Consistent records can still
document failed readout, faults or truncated diagnostics. Host traces are separate.
"""

import argparse
import hashlib
import json
import struct
from array import array
from bisect import bisect_left
from collections import deque
from pathlib import Path

if __package__:
    from . import (
        m2_consume_reader as consume,
    )
    from . import (
        m2_incident_reader as incident,
    )
    from . import (
        m2_window_reader as window,
    )
else:
    import m2_consume_reader as consume
    import m2_incident_reader as incident
    import m2_window_reader as window

require = window.require
SIZES = {0: 262, 2: 266, 3: 239, 4: 175, 5: 240, 6: 263, 7: 52, 10: 130, 11: 47, 12: 50}
FIELDS = {
    "registered": 3,
    "bind": 1,
    "rx": 4,
    "tick": 9,
    "trigger": 3,
    "progress": 8,
    "seal": 5,
    "page": 2,
    "stop": 3,
    "summary": 17,
}
FIELDS["try"] = 15


def load(path):
    return json.loads(path.read_bytes())


class Review:
    """Fold the cooperative peer log in emission order.

    Keep at most one tick's attempt groups and the bounded firmware
    diagnostics. The compact successful-source index links delayed RX
    stamps without keeping CSV rows in memory.
    """

    def __init__(self, path, data):
        self.data = data
        self.seconds = data["sustain"]
        self.rate = data["rate"]
        require(
            type(self.seconds) is int
            and 1 <= self.seconds <= 1800
            and self.rate in (115200, 1000000, 2000000)
            and data["method"] == "duck_state"
            and data["case"] == "baseline"
            and data["incident"] is True
            and data["shadow_load"] is True
            and data["queue_trace"] is True
            and not data["stall_ms"]
            and not data.get("sensor_replay")
            and 3004 <= data["trigger_seq"] <= 3042,
            "unsupported sustain fixture",
        )
        board = (path / "board.bin").read_bytes()
        require(
            hashlib.sha256(board).hexdigest() == data["trace_sha256"]["board.bin"],
            "board hash",
        )
        require(3126 * 4 <= len(board) <= 3846 * 4 and not len(board) % 4, "board size")
        raw = list(struct.unpack(f"<{len(board) // 4}I", board))
        self.rt = raw[:142]
        self.w = raw[142:1878]
        c = raw[1878:3104]
        self.marker = m = raw[3104:3118]
        self.i = raw[3118:]
        require(
            m[0] == 0x4D324231
            and any(m[1:5])
            and m[5:7] == [0, 0]
            and m[8] == 2999
            and m[10:] == [self.rate, self.rate, 0, 0],
            "M2B1 identity",
        )
        self.tag = struct.pack("<4I", *m[1:5]).hex()
        n = consume.length(c[:10])
        self.early = consume.decode(c[:n])
        require(
            not any(c[n:]) and self.early["session"] == m[5], "M2C1 padding/session"
        )
        self.writes = deque(self.early["writes"])
        require(len(self.i) == incident.length(self.i[:8]), "M2I1 length")
        require(self.w[:3] == [0x4D325731, 96, 18] and self.w[5] <= 96, "M2W1 header")
        self.blocks = [self.rt, self.w[: 8 + 18 * self.w[5]], c[:n], m, self.i]
        self.counts = [0x4D325131] + [0] * 77
        self.counts[8] = 0x40100
        self.seq = self.sample = self.batch = self.command = self.rx = self.source = 0
        self.bind = self.cycle = self.pages = self.time = self.start = self.reports = 0
        self.progress = self.seal = self.stop = self.summary = None
        self.active = self.closing = self.triggered = False
        self.groups = {}
        self.prior = (0, 0, 0)
        self.maximum = self.incoming = self.expired = self.invalid = self.gaps = (
            self.period
        ) = 0
        self.first = self.bits = self.faults = self.refused = self.cause = (
            self.trigger
        ) = 0
        self.calls = self.failed = self.sparse = self.overflow_at = 0
        self.last_progress = self.last_link = None
        self.failed_groups = []
        self.loss_groups = []
        self.sources = array("I")  # one 32-bit stamp per successful main report
        self.first_take = 0
        self.max_cost = self.cost_upper = self.tick_check = 0

    def tick(self, v):
        take, seq, sample, now, batch, cmd, src, online, active = v
        require(
            (not self.command or self.source)
            and seq == self.seq + 1
            and take <= sample <= now
            and online == 1,
            "tick order/online",
        )
        require(
            (batch, cmd, src)
            == (self.batch, self.command if batch else 0, self.source if batch else 0),
            "selection",
        )
        require(active == int(seq >= 3000 and not self.seal), "probe interval")
        period = sample - self.sample
        self.first_take = self.first_take or take
        self.seq, self.sample, self.time, self.batch = seq, sample, now, 0
        self.tick_check = now
        self.active = bool(active)
        if not active:
            return
        if seq <= 3063:
            t = self.early["takes"][seq - 3000]
            require(
                (t.tick, t.start_us, t.batch, t.accepted) == (seq, take, batch, cmd)
                and max(t.take_us, t.adopted_us) <= sample,
                "M2C1 tick",
            )
        self.start = self.start or now
        self.closing = now - self.start >= self.seconds * 1000000
        q = self.counts
        q[1] += batch
        q[2] += bool(batch)
        if batch > 1:
            q[3] += batch - 1
            if not q[4]:
                q[4:7] = [seq, cmd, batch]
        self.period = max(self.period, period)
        prior, source, adopted = self.prior
        bad = 16 if not 0 < period <= 20000 or now - take > 20000 else 0
        if now - sample > 20000:
            bad |= 32
        if prior:
            self.maximum = max(self.maximum, now - source)
            if now - adopted >= 75000:
                bad |= 2
            if now - source >= 75000:
                bad |= 4
                self.expired += 1
        elif now - self.start >= 75000:
            bad |= 1
        if batch:
            if prior and cmd != prior + 1:
                bad |= 256
                self.gaps += 1
            if prior and src <= source:
                bad |= 512
            if now - src >= 75000:
                bad |= 8
                self.invalid += 1
            self.incoming = max(self.incoming, now - src)
            self.prior = (cmd, src, now)
        if bad and not self.first:
            self.first, self.bits = seq, bad
        self.faults |= bad
        row = incident.Tick(
            seq,
            take,
            take,
            sample,
            sample,
            sample,
            now,
            batch,
            cmd,
            src,
            self.rx if batch else 0,
            prior,
            source,
            adopted,
            4 + bool(prior) + 2 * bool(batch),
            0,
            0,
            self.refused,
        )
        if not self.trigger:
            self.cause = incident.reason(row)
            if self.cause:
                self.trigger = seq
        index = seq - (self.i[6] - self.i[3] + 1)
        if 0 <= index < self.i[3]:
            offset = 8 + 18 * index
            saved = self.i[offset : offset + 18]
            require(
                take <= saved[2] <= sample
                and list(row._replace(take=saved[2])) == saved,
                "M2I1 tick",
            )

    def attempt(self, v):
        (
            start,
            seq,
            ch,
            index,
            room,
            queued,
            sent,
            credit,
            ack,
            ack_ms,
            credits,
            credit_ms,
            reason,
            size,
            end,
        ) = v
        require(
            seq == self.seq > 0
            and start <= end
            and SIZES.get(ch) == size
            and sent <= queued <= 4
            and credit <= 127
            and room == 256 * max(0, min(4, credit) - queued)
            and reason == (3 if room < size else 0),
            "try geometry or refusal",
        )
        require(max(ack_ms, credit_ms) <= start // 1000, "future link progress")
        if self.last_link:
            for a, b in zip(((ack, ack_ms), (credits, credit_ms)), self.last_link):
                require(
                    a == b or (a[0] > b[0] and a[1] >= b[1]), "link progress regression"
                )
        self.last_link = ((ack, ack_ms), (credits, credit_ms))
        self.time = end
        if index == 1:
            require(
                (not self.groups and not ch)
                or (
                    self.groups and ch > max(self.groups) and not self.groups[0][-1][12]
                ),
                "channel order",
            )
            self.groups[ch] = []
        g = self.groups.get(ch)
        require(g is not None and index == len(g) + 1, "attempt index")
        if g:
            bulk = ch in (2, 6)
            require(
                ch == max(self.groups)
                and g[-1][12]
                and index <= (4 if not ch or bulk else 3)
                and g[-1][-1] - g[0][0] < (3400 if not ch else 4200 if bulk else 2700),
                "illegal retry",
            )
        g.append(v)
        if not self.active:
            require(self.progress is None, "progress outside interval")
            return
        p = self.progress
        self.progress = None
        require(p and p[:4] == v[:4] and p[5] <= start // 1000, "progress identity")
        if self.last_progress:
            old = self.last_progress
            require(
                all(x >= y for x, y in zip(p[4:], old))
                and (p[4] > old[0] or p[5] == old[1]),
                "progress regression",
            )
        self.last_progress = p[4:]
        self.calls += 1
        if not reason and index == 1:
            return
        self.failed += bool(reason)
        self.sparse += 1
        if self.sparse > 96:
            self.overflow_at = self.overflow_at or seq
            return
        pos = 8 + (self.sparse - 1) * 18
        r = self.w[pos : pos + 18]
        require(
            r[:4] == [seq, ch + (index << 8) + (reason << 16), 0, start]
            and start <= r[6] <= end <= r[4]
            and r[5] == 0
            and r[7:]
            == [
                room + (size << 16),
                0x40100,
                queued + (sent << 8) + (credit << 16) + (3 << 24),
                *p[4:6],
                ack,
                ack_ms,
                credits,
                credit_ms,
                *p[6:],
            ],
            "M2W1 sparse attempt",
        )
        self.time = r[4]

    def finish_report(self):
        if not self.seq:
            return
        require(0 in self.groups, "missing primary")
        success = not self.groups[0][-1][12]
        if success:
            n = self.reports
            slot = n % 500
            required = {0}
            optional = set()
            for ch, condition in (
                (2, slot == 47),
                (6, n % 100 == 53),
                (7, n % 20 == 6),
                (10, n % 10 == 0),
                (11, n % 100 == 99),
                (12, n % 100 == 95),
            ):
                if condition:
                    required.add(ch)
            if slot == 73:
                optional.add(3)
            if slot in (17, 29, 87):
                optional.add(4)
            if 104 <= slot <= 384 and slot % 20 == 4:
                optional.add(5)
            require(
                required <= self.groups.keys() <= required | optional,
                "auxiliary schedule",
            )
            self.reports += 1
            self.sources.append(self.sample)
        if self.active:
            self.cost_upper = max(self.cost_upper, self.time - self.tick_check)
            if not success:
                self.refused = self.refused or self.seq
            q = self.counts
            for ch, g in self.groups.items():
                first, last = g[0], g[-1]
                ok = not last[12]
                self.max_cost = max(self.max_cost, last[-1] - first[0])
                for i, val in enumerate(
                    (1, ok, len(g) - 1, bool(first[12]), ok and len(g) > 1)
                ):
                    q[13 + 5 * ch + i] += val
                if not ch and first[12]:
                    q[11] += 1
                    if q[11] <= 12:
                        self.failed_groups.append(g)
                if not ok:
                    q[12] += 1
                    if q[12] <= 4:
                        self.loss_groups.append(g)
        self.groups = {}

    def event(self, k, v):
        require(
            not self.summary and (not self.stop or k == "summary"), "record after stop"
        )
        require(not self.closing or k == "seal", "missing seal")
        require(not self.progress or k == "try", "missing try")
        if k == "summary":
            require(self.stop is not None, "summary without stop")
            self.summary = v
            return
        stamp = v[1] if k == "seal" else v[0]
        require(
            stamp >= self.time and (k != "seal" or stamp == self.time),
            "MCU clock regression or displaced seal",
        )
        self.time = stamp
        if k in ("tick", "stop"):
            self.finish_report()
        if k == "tick":
            self.tick(v)
        elif k == "registered":
            require(
                self.cycle < v[1] <= stamp // 1000 and not v[2], "route registration"
            )
            self.cycle = v[1]
        elif k == "bind":
            require(
                not self.bind
                and 1 <= self.seq < 3000
                and self.sample <= self.marker[7] <= stamp,
                "binding",
            )
            self.bind = stamp
        elif k == "trigger":
            require(
                not self.triggered
                and v[1:] == (self.seq, 0)
                and self.seq == self.data["trigger_seq"]
                and not self.groups,
                "trigger",
            )
            self.triggered = True
        elif k == "progress":
            require(self.active, "out-of-window progress")
            self.progress = v
        elif k == "try":
            self.attempt(v)
        elif k == "rx":
            _, cmd, src, pending = v
            require(
                cmd == self.command + 1
                and pending == self.batch
                and (not self.command or self.source),
                "RX sequence",
            )
            pos = bisect_left(self.sources, src)
            require(
                not src
                or (pos < len(self.sources) and self.sources[pos] == src)
                or (self.groups and src == self.sample and not self.groups[0][-1][12]),
                "unknown source",
            )
            if 2999 <= self.seq < 3063:
                w = self.writes.popleft() if self.writes else None
                require(
                    w
                    and (w.seq, w.source_us, w.rx_us, w.reconnects)
                    == (cmd, src, stamp, 0),
                    "M2C1 write",
                )
            require(src or self.seal, "terminal command before seal")
            self.command, self.source, self.rx = cmd, src, stamp
            self.batch += 1
        elif k == "seal":
            require(
                self.closing
                and not self.seal
                and v
                == (
                    self.seq,
                    self.time,
                    self.time - self.start,
                    self.seq - 2999,
                    int(self.seconds == 1800),
                ),
                "seal identity",
            )
            self.seal = v
            self.closing = self.active = False
        elif k == "page":
            self.pages += 1
            require(
                self.seal and self.seq >= 183350 and self.pages == v[1], "page order"
            )
        elif k == "stop":
            require(
                self.seal
                and v[1:] == (self.command, self.batch)
                and self.batch
                and not self.source,
                "missing source-zero stop",
            )
            self.stop = v

    def finalize(self, path):
        require(
            self.stop
            and self.summary
            and self.seal
            and self.bind
            and self.triggered
            and self.cycle
            and not self.writes,
            "incomplete run",
        )
        seq, _check, elapsed, ticks, sealed = self.seal
        rt = self.rt
        # CSV brackets the operation but lacks the exact start and end
        # of rtSend. Check cost bounds rather than inventing microseconds.
        self.counts[10] = rt[10]
        require(
            rt[:78] == self.counts and self.max_cost <= rt[10] <= self.cost_upper,
            "M2Q1 counters",
        )
        for offset, capacity, groups in (
            (78, 12, self.failed_groups),
            (126, 4, self.loss_groups),
        ):
            events = [
                [
                    {
                        "seq": a[1],
                        "channel": a[2],
                        "reason": a[12],
                        "start_us": a[0],
                        "returned_us": a[-1],
                        "snapshot": {"writable": a[4], "size": a[13]},
                    }
                    for a in g
                ]
                for g in groups
            ]
            window.check_events(rt, offset, capacity, events)
        require(
            self.w[3:8]
            == [
                self.calls,
                self.failed,
                min(96, self.sparse),
                max(0, self.sparse - 96),
                self.overflow_at,
            ]
            and not any(self.w[8 + 18 * self.w[5] :])
            and self.calls == self.marker[9],
            "M2W1 counters",
        )
        if not self.overflow_at:
            window.decode(self.blocks[1], rt)
        require(
            self.i[4:8]
            == [
                self.trigger,
                self.cause,
                min(self.trigger + 12, seq) if self.trigger else seq,
                seq,
            ],
            "M2I1 boundary",
        )
        attempts = (
            [{"seq": self.refused, "channel": 0, "reason": 3}] if self.refused else []
        )
        incident.decode(self.i, self.marker, attempts, self.early)
        s = self.summary
        require(
            s[0] == self.pages
            and s[2:12]
            == (
                ticks,
                rt[2],
                self.maximum,
                self.incoming,
                self.expired,
                self.invalid,
                self.gaps,
                self.faults,
                self.first,
                self.bits,
            )
            and s[15:] == (self.rate, self.period)
            and s[13] >= self.last_progress[2],
            "summary mismatch",
        )
        # nextTick advances in exact slots. Initial and final wake-up jitter
        # are not recorded, so only a consistency bound is observable.
        require(
            abs(self.stop[0] - self.first_take - (self.seq + s[1]) * 10000) < 20000,
            "missed tick count",
        )
        d = self.data
        require(
            d["peer_stop"]
            == {"rx_us": self.rx, "take_us": self.stop[0], "batch": self.stop[2]}
            and d["terminal"]["command"] == self.command,
            "stop identity",
        )
        end = load(path / "end.json")
        require(
            end == {k: d[k] for k in ("status", "clocks", "sustain")}, "end metadata"
        )
        trace = d["trace"]
        # Replay read_twice and the terminal marker validation. The first
        # overflowing M2W1 header aborts the read before its payload.
        expected = [3239, *range(135, 277, 40), 277]
        if not self.overflow_at:
            for start, width, block in (
                (277, 8, self.blocks[1]),
                (2013, 10, self.blocks[2]),
                (3253, 8, self.i),
            ):
                if start == 2013:
                    expected.append(start)
                if start == 3253:
                    expected.extend([*range(135, 277, 40), start])
                expected.extend(range(start + width, start + len(block), 40))
                expected.extend(range(start, start + len(block), 40))
            expected.extend([3239, 3239])
        pages = []
        previous = trace["start"]
        for a in trace["checks"]:
            require(previous <= a["lock_start"] <= a["lock_end"], "read lock timing")
            previous = a["lock_end"]
            if "page" in a:
                require(
                    len(pages) < len(expected) and expected[len(pages)] == a["index"],
                    "read page offset",
                )
                require(previous <= a["call_start"] <= a["call_end"], "page timing")
                previous = a["call_end"]
                pages.append(a["page"])
        require(
            trace["checks"]
            and previous <= trace["end"]
            and d["clocks"]["read"] <= trace["start"] * 1e9 + 1
            and trace["end"] * 1e9 <= d["clocks"]["end"] + 1,
            "read bounds",
        )
        if trace["detail"] == "incomplete M2W1 (overflow)":
            require(
                self.overflow_at and self.pages == len(expected),
                "unconfirmed M2W1 overflow",
            )
        require(
            pages == list(range(1, len(pages) + 1))
            and self.pages <= len(pages) <= self.pages + 1,
            "read trace",
        )
        status = d["status"]
        complete = status == "complete"
        if complete:
            require(
                sealed
                and not self.overflow_at
                and self.pages == len(pages) == len(expected)
                and not trace["failure"]
                and d["trace_ok"]
                and self.seq >= 183350,
                "invalid success claim",
            )
            require(
                load(path / "blocks.json") == self.blocks,
                "paged data differs from board",
            )
            require(load(path / "joint.json")["tag"] == self.tag, "paired capture tag")
        else:
            require(
                trace["failure"]
                and status == f"{trace['failure']}: {trace['detail']}"
                and not any(
                    (path / f).exists()
                    for f in ("blocks.json", "joint.json", "verified.bin")
                ),
                "inconsistent failed read",
            )
        reasons = []
        if not sealed:
            reasons.append("short run, no 1800 s seal")
        if self.overflow_at:
            reasons.append("M2W1 overflow")
        if not complete:
            reasons.append(status)
        if self.faults:
            reasons.append(f"probe fault bits {self.faults}")
        if rt[3]:
            reasons.append(f"{rt[3]} overwritten commands")
        if rt[12]:
            reasons.append(f"{rt[12]} final refusals")
        if any(s[12:15]):
            reasons.append("transport errors/retries/expired replies")
        if s[1]:
            reasons.append("scheduler slots missed")
        if d["pacer_exit"] or not d["trace_ok"]:
            reasons.append("pacer or trace error")
        return {
            "consistent": True,
            "eligible_for_acceptance": False,
            "reasons": reasons,
            "tag": self.tag,
            "status": status,
            "read_complete": complete,
            "seal_1800s": bool(sealed),
            "first_seq": 3000,
            "last_seq": seq,
            "elapsed_us": elapsed,
            "ticks": ticks,
            "ticks_total": self.seq,
            "missed": s[1],
            "pages": self.pages,
            "attempts": self.calls,
            "failed_attempts": self.failed,
            "sparse": self.sparse,
            "overflow": self.w[6],
            "first_overflow": self.overflow_at,
            "primary_lost": rt[13] - rt[14],
            "primary_recovered": rt[17],
            "first_primary_lost": self.refused,
            "final_refusals": rt[12],
            "incident_trigger": self.trigger,
            "incident_bits": self.cause,
            "packets": rt[2],
            "overwritten": rt[3],
            "max_period_us": self.period,
            "max_source_us": self.maximum,
            "max_adopted_us": self.incoming,
            "source_expired": self.expired,
            "invalid_source": self.invalid,
            "sequence_errors": self.gaps,
            "faults": self.faults,
            "first_fault": self.first,
            "first_bits": self.bits,
            "stop_command": self.command,
            "stop_batch": self.stop[2],
            "rx_errors": s[12],
            "retransmits": s[13],
            "reply_expired": s[14],
        }


def check(path: Path) -> dict:
    path = Path(path)
    data = load(path / "read.json")
    for key in ("handlers", "aux"):
        data.pop(key, None)
    review = Review(path, data)
    digest = hashlib.sha256()
    with (path / "mcu.csv").open("rb") as stream:
        for n, line in enumerate(stream, 1):
            digest.update(line)
            try:
                k, *fields = line.decode("ascii").rstrip("\n").split(",")
                require(
                    FIELDS.get(k) == len(fields)
                    and all(x.isdecimal() and len(x) <= 10 for x in fields),
                    "record format",
                )
                v = tuple(map(int, fields))
                require(max(v) <= 0xFFFFFFFF, "uint32 field")
                review.event(k, v)
            except ValueError as e:
                raise ValueError(f"mcu.csv line {n}: {e}") from e
    require(digest.hexdigest() == data["trace_sha256"]["mcu.csv"], "MCU hash")
    return review.finalize(path)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    try:
        result = check(parser.parse_args().folder)
    except (OSError, ValueError, KeyError, IndexError, TypeError, struct.error) as exc:
        print(
            json.dumps(
                {
                    "consistent": False,
                    "error": str(exc),
                    "eligible_for_acceptance": False,
                }
            )
        )
        raise SystemExit(2)
    print(json.dumps(result, indent=2))
    raise SystemExit(int(bool(result["reasons"])))
