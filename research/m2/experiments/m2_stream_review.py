"""Review isolated rt02 simulations. No connection, configuration or actuation.

Map the oldest outstanding MCU segment to the first reverse frame covering
it. Counts are unwrapped from the start of this one session. Refuse traces
with retransmission or ambiguity. Only the byte pacer's own times are
subtracted to compare the two wire directions.
"""

import argparse
import csv
import hashlib
import json
import re
import struct
import sys
from collections import defaultdict
from itertools import pairwise
from pathlib import Path
from typing import NamedTuple

if __package__:
    from . import m2_consume_reader as consume
    from . import m2_cpu_load
    from . import m2_host_timing as host
    from . import m2_incident_reader as incident
    from . import m2_ingress_review as ingress
    from . import m2_shadow_load as shadow
    from . import m2_shadow_review as shadow_review
    from . import m2_window_reader as window
else:
    import m2_consume_reader as consume
    import m2_cpu_load
    import m2_host_timing as host
    import m2_incident_reader as incident
    import m2_ingress_review as ingress
    import m2_shadow_load as shadow
    import m2_shadow_review as shadow_review
    import m2_window_reader as window

require = host.require
UP, DOWN = "to_go", "to_cpp"


class Frame(NamedTuple):
    first_in: int
    last_in: int
    first_out: int
    last_out: int
    kind: int
    seq: int
    ack: int
    credit: int
    size: int

    @property
    def residence(self):
        return self.last_out - self.first_in


class Attempt(NamedTuple):
    start: int
    seq: int
    channel: int
    index: int
    room: int
    queued: int
    sent: int
    credit: int
    acknowledged: int
    ack_ms: int
    credits: int
    credit_ms: int
    reason: int
    size: int
    end: int


def pair_frames(lines, stats=None):
    """No 8-bit ID lookup by itself. Each cumulative ACK covers a prefix."""
    segments = {UP: [], DOWN: []}
    confirmed = {UP: [], DOWN: []}
    last = {}
    reset = False
    for row in csv.reader(lines):
        if not row or row[0] != "wire":
            continue
        direction = row[1]
        require(direction in segments and len(row) == 11, "frame header")
        f = Frame(*map(int, row[2:]))
        require(
            0 <= f.first_in <= f.last_in <= f.last_out
            and f.first_in <= f.first_out <= f.last_out
            and 0 <= f.seq < 256
            and 0 <= f.ack < 256
            and 0 <= f.credit <= 127
            and 0 <= f.size <= 256,
            "frame fields",
        )
        if direction in last:
            prior = last[direction]
            require(
                prior.last_in <= f.first_in and prior.last_out <= f.last_out,
                "frame order",
            )
        last[direction] = f
        if f.kind in (4, 5, 6):
            require(f.kind == 6 or not any(segments.values()), "session restarted")
            reset |= f.kind == 6
            continue
        require(not reset and f.kind in (1, 2), "ambiguous retransmission")
        if f.kind == 1:
            require(
                f.seq == len(segments[direction]) % 256 and f.size,
                "sequence gap or retransmission",
            )
            segments[direction].append(f)
            require(
                len(segments[direction]) - len(confirmed[direction]) <= 4,
                "too many outstanding segments",
            )
        else:
            require(not f.size, "nonempty ACK")
        opposite = DOWN if direction == UP else UP
        base = len(confirmed[opposite])
        count = (f.ack - base) % 256
        require(
            count <= 4 and base + count <= len(segments[opposite]),
            "unseen acknowledgement",
        )
        # A frame cannot acknowledge bytes that have not left this pacer.
        # Hold back ambiguous overlaps instead of assigning a direction.
        if count:
            require(
                segments[opposite][base + count - 1].last_out <= f.first_in,
                "ambiguous ACK timing",
            )
        confirmed[opposite].extend([f] * count)
    require(all(segments.values()), "missing wire direction")
    if stats is not None:
        ((rate, rx, tx),) = re.findall(
            r"relay final rate=(\d+) switches=1 failures=0 rx_errors=0 retrans=0 rx_bytes=(\d+) tx_acked=(\d+)",
            stats["log"],
        )
        require(
            int(rate) == stats["rate"]
            and int(rx) == sum(f.size for f in segments[UP])
            and int(tx) == sum(f.size for f in segments[DOWN][: len(confirmed[DOWN])]),
            "router byte totals",
        )
        stats["down_without_ack"] = len(segments[DOWN]) - len(confirmed[DOWN])
        stats["up_without_ack"] = len(segments[UP]) - len(confirmed[UP])
    return segments[UP], confirmed[UP]


def clock_checks(data, events, pace, router):
    case = data["case"]
    ((stamp, seq, until),) = events["trigger"]
    require(seq == data["trigger_seq"] and 3004 <= seq <= 3042, "trigger")
    require(
        (case in ingress.PULSES and data.get("ingress") is True)
        or (case in ("ackwrite", "peerread") and data.get("ack_trace") is True)
        or case in ("baseline", "router", "handler", "link", "up", "down")
        or (
            case in ("inference", *m2_cpu_load.CASES)
            and data.get("shadow_load") is True
        ),
        "probe type",
    )
    hold = data["stall_ms"]
    require(hold == 0 if case == "baseline" else 1 <= hold <= 150, "duration")
    require(
        events.get("rx_only", []) == ([(hold * 1000,)] if case == "peerread" else []),
        "read pulse",
    )
    if case in ("link", "peerread"):
        ((resume,),) = events["resume"]
        require(resume >= until == stamp + hold * 1000, "link pulse")
    else:
        require(not events["resume"] and not until, "unexpected link pulse")
    pulses = re.findall(r"wire_pause (to_cpp|to_go) start_ns=(\d+) end_ns=(\d+)", pace)
    if case in ("up", "down"):
        ((direction, start, end),) = pulses
        require(
            direction == (UP if case == "up" else DOWN)
            and int(end) - int(start) == hold * 10**6,
            "wire pulse",
        )
    else:
        require(not pulses, "unexpected wire pulse")
    pause = re.findall(
        r"router_pause requested_us=(\d+) elapsed_us=(\d+) read_B=(\d+) received_before_B=(\d+) received_after_B=(\d+)",
        router,
    )
    if case == "router":
        (pulse,) = pause
        wanted, actual, read, before, after = map(int, pulse)
        require(
            actual >= wanted == hold * 1000
            and 0 <= read <= before <= after <= read + 2048,
            "router pulse",
        )
        return after - read
    require(not pause, "unexpected router pulse")
    return 0


def match_attempts(events, blocks, method, *, full_tail=()):
    rt, words = blocks[:2]
    decoded = window.decode(words, rt)
    sparse = iter(decoded["attempts"])
    attempts = [Attempt(*a) for a in events["try"] if 3000 <= a[1] <= 3063]
    require(
        len(attempts) == decoded["calls"] == len(events["progress"]), "sparse coverage"
    )
    groups = defaultdict(list)
    require(method in ("dqs", "duck_state"), "unexpected state method")
    for a, progress in zip(attempts, events["progress"], strict=True):
        require(
            tuple(a[:4]) == progress[:4] and not progress[6],
            "progress mismatch or retransmission",
        )
        require(a.channel or a.size == (255 if method == "dqs" else 262), "state size")
        require(
            a.reason in (0, 3)
            and (a.reason == 3) == (a.size > a.room and a not in full_tail),
            "refusal reason",
        )
        group = groups[a.seq, a.channel]
        require(
            a.index == len(group) + 1 and (not group or group[-1].reason),
            "attempt order",
        )
        group.append(a)
        if a.reason or a.index != 1:
            row = next(sparse, None)
            require(
                row is not None
                and (
                    row["start_us"],
                    row["seq"],
                    row["channel"],
                    row["index"],
                    row["reason"],
                )
                == (*a[:4], a.reason),
                "different attempt",
            )
            snap = row["snapshot"]
            fields = (
                "writable",
                "queued",
                "sent",
                "credit",
                "acknowledged",
                "ack_ms",
                "credits",
                "credit_ms",
            )
            require(
                tuple(snap[key] for key in fields) == a[4:12]
                and snap["size"] == a.size,
                "different capacity",
            )
            fields = ("polls", "poll_ms", "retransmits", "sent_frames")
            require(
                tuple(snap[key] for key in fields) == progress[4:],
                "different link progress",
            )
    require(next(sparse, None) is None, "unpaired attempt")
    require(
        [seq for seq, ch in groups if not ch] == list(range(3000, 3064)),
        "incomplete sampling",
    )
    return groups


def diagnostic_phase(events, groups, slot, callbacks, *, trigger=3032, pause_report=150):
    """Replay the fixture's successful-report counter, not absolute tick modulo."""
    require(type(slot) is int and slot in (150, 151, 152, 154), "diagnostic slot")
    require(type(trigger) is int and trigger in (3032, 3033), "diagnostic trigger")
    require(
        type(pause_report) is int
        and (pause_report == 150 or (pause_report in (149, 153, 154) and slot in (150, 154))),
        "pause report",
    )
    counter = pause_report - (trigger - 3000)
    expected = []
    target = None
    selected = slot
    due = []
    auxiliary = []
    for seq in range(3000, 3064):
        expected.append((seq, counter, slot))
        main = groups[seq, 0]
        if main[-1].reason:
            continue
        channels = []
        if counter % 20 == 4:
            channels.append(5)
        if counter == 153:
            channels.append(6)
        if counter % 20 == 6:
            channels.append(7)
        if counter == 154 and slot == 154 and main[-1].room != 1024:
            selected = 155
        if counter == selected:
            target = seq
        if counter == selected or (counter != 150 and counter % 10 == 0):
            channels.append(10)
            due.append(seq)
        auxiliary.extend((seq, ch) for ch in channels)
        counter += 1
    require(events["phase"] == expected, "diagnostic counter")
    require([key for key in groups if key[1]] == auxiliary, "diagnostic placement")
    require(
        expected[trigger - 3000][1] == pause_report
        and target in due
        and (slot in (152, 154) or target == trigger + slot - pause_report),
        "missed comparison",
    )
    aux = [groups[key] for key in auxiliary]
    for (seq, ch), g in zip(auxiliary, aux, strict=True):
        require(
            groups[seq, 0][-1].end <= g[0].start <= g[-1].end
            and all(a.size == {5: 240, 6: 263, 7: 52, 10: 130}[ch] for a in g),
            "auxiliary size or order",
        )
    diagnostics = [groups[seq, 10] for seq in due]
    times = [g[-1].end for g in diagnostics if not g[-1].reason]
    require(len(times) >= 2 and times == sorted(times), "diagnostic timeline")
    # Synthetic diagnostic bytes have no source tag. Only match by order if
    # full-stream successful enqueue and callback counts agree.
    sent = [a for a in events["try"] if a[2] == 10 and not a[12]]
    host_ns = [t for t, name, n in callbacks if name == "duck_diagnostics" and n == 108]
    require(
        len(sent) == len(host_ns)
        and all(type(t) is int for t in host_ns)
        and all(a < b for a, b in pairwise(host_ns)),
        "diagnostic callbacks",
    )
    observed = [
        (a[-1], t) for a, t in zip(sent, host_ns, strict=True) if 3000 <= a[1] <= 3063
    ]
    require([t for t, _ in observed] == times, "diagnostic window")
    if slot == 154 or pause_report != 150:
        pairs = [a for a in events["try"] if a[2] == 6 and not a[12]]
        received = [t for t, name, n in callbacks if name == "duck_pair" and n == 248]
        require(
            len(pairs) == len(received)
            and all(type(t) is int for t in received)
            and all(a < b for a, b in pairwise(received)),
            "pair callbacks",
        )
    focus = groups[target, 10]
    return {
        "diag_slot": slot,
        "diag_tick": target,
        "diag_sent": not focus[-1].reason,
        "diag_room": focus[0].room,
        "diag_gap_us": max(b - a for a, b in pairwise(times)),
        "diag_host_gap_ns": max(b[1] - a[1] for a, b in pairwise(observed)),
        "next_room": groups[trigger + 1, 0][0].room,
        "next_sent": not groups[trigger + 1, 0][-1].reason,
        "aux_ok": sum(not g[-1].reason for g in aux),
        "aux_total": len(aux),
        "aux_max_us": max(g[-1].end - g[0].start for g in aux),
    }


def tail_timing(files, data, events, groups, seq, *, pair_split=False):
    """Simulator only. Relate the exact state DATA pair to callback and dispatch."""
    wire = files["pace.log"].decode().splitlines()
    ((epoch,),) = [tuple(map(int, r[1:])) for r in csv.reader(wire) if r[0] == "epoch"]
    ((_, zero),) = [
        tuple(map(int, r[1:]))
        for r in csv.reader(files["mcu.csv.ack"].decode().splitlines())
        if r[0] == "applied_count"
    ]
    frames, _ = pair_frames(wire)
    a = groups[seq, 0][-1]
    index = a.acknowledged + a.queued
    shared = (seq, 1, 1) in events.get("tail", [])
    require(not (shared and pair_split), "two uses of a state tail")
    require(
        not a.reason and a.size == 262 and 0 <= index < len(frames) - 1
        and frames[index].size == 256
        and frames[index + 1].size == (13 if pair_split else 136 if shared else 6),
        "state DATA pair",
    )
    ((_, sample, entered, end),) = [h for h in data["handlers"] if h[0] == seq]
    ((tick_sample,),) = [(r[2],) for r in events["tick"] if r[1] == seq]
    start = zero + sample * 1000
    delivered = epoch + frames[index + 1].last_out
    require(
        sample == tick_sample and sample <= a.start
        and start <= epoch + frames[index].first_in <= delivered <= entered <= end,
        "state tail clocks",
    )
    rows = host.decode(files["host.bin"])
    sent = [r for r in rows if r.outcome == host.SENT and r.source == seq]
    require(
        len(sent) <= 1
        and all(r.sample_us == sample and end <= r.rx_ns <= r.begin for r in sent),
        "state tail dispatch",
    )
    return {
        "state_tail_bytes": frames[index + 1].size,
        "sample_to_callback_ns": entered - start,
        "sample_to_send_ns": sent[0].begin - start if sent else None,
        "wire_to_callback_ns": entered - delivered,
    }


def full_tail_attempts(events, data, frames):
    """Confirm each full-window append using the exact two DATA ordinals."""
    enabled = data.get("full_tail", False)
    require(
        type(enabled) is bool
        and events.get("full_tail", []) == ([(1,)] if enabled else []),
        "full tail mode",
    )
    policy = data.get("tail_policy")
    require(
        events.get("no_open_tail", []) == ([(1,)] if policy in ("separate", "pressure") else [])
        and (policy is None or (
            policy in ("separate", "pressure", "always") and enabled == (policy != "separate")
        )),
        "tail policy",
    )
    merged = {i for i, ok, used in events["tail"] if ok and used}
    accepted = set()
    previous = None
    for row in events["try"]:
        a = Attempt(*row)
        if not a.reason and a.size > a.room:
            require(
                enabled
                and a.channel == 10 and a.index == 1 and a.seq in merged
                and a.room == 0 and a.size == 130
                and a.queued == 4 and a.sent <= 2 and a.credit >= 4
                and previous is not None and previous.seq == a.seq
                and not previous.channel and not previous.reason
                and previous.size == 262 and previous.queued == 2
                and previous.acknowledged == a.acknowledged
                and previous.sent == a.sent and previous.end <= a.start,
                "full tail predecessor",
            )
            last = a.acknowledged + 3
            require(
                3 <= last < len(frames)
                and frames[last - 1].size == 256 and frames[last].size == 136,
                "full tail DATA",
            )
            accepted.add(a)
        previous = a
    if policy in ("separate", "pressure"):
        require(merged == {a.seq for a in accepted}, "unexpected open tail")
    return accepted


def review_tails(events, data, wire):
    """Match simulator tags, separate host callbacks and observed DATA lengths."""
    records = events.get("tail", [])
    require(records and data.get("diagnostic_slot") == 150, "tail fixture")
    final = {}
    for row in events["try"]:
        if row[2] == 10:
            final[row[1]] = int(not row[12])
    require(
        [(seq, ok) for seq, ok, _ in records] == list(final.items())
        and all(0 <= used <= ok for _, ok, used in records),
        "tail accounting",
    )
    sent = [seq for seq, ok, _ in records if ok]
    require(
        data.get("tail_callbacks")
        == [[i, (i.to_bytes(4, "little") + bytes(104)).hex()] for i in sent],
        "tail payload",
    )
    times = [t for t, name, n in data["aux"] if name == "duck_diagnostics" and n == 108]
    ends = {i: end for i, _, _, end in data["handlers"]}
    require(
        len(times) == len(sent)
        and all(
            i in ends and ends[i] <= t
            for i, t in zip(sent, times, strict=True)
            if 3000 <= i <= 3063
        ),
        "tail callback order",
    )
    frames, _ = pair_frames(wire.splitlines())
    merged = [j for j, frame in enumerate(frames) if frame.size == 136]
    require(
        len(merged) == sum(used for _, _, used in records)
        and all(j > 0 and frames[j - 1].size == 256 for j in merged),
        "tail wire accounting",
    )
    window = [(ok, used) for i, ok, used in records if 3000 <= i <= 3063]
    return {
        "tail_segments": len(merged),
        "tail_shared": sum(used for _, used in window),
        "tail_separate": sum(ok - used for ok, used in window),
        "tail_rejected": sum(1 - ok for ok, _ in window),
    }


def diagnostic_followup(rows, matched, source, sent):
    """Trace the first state after the pause starts through the frozen MCU join."""
    published = [r for r in rows if r.outcome == host.PUBLISHED and r.source == source]
    commands = [r for r in rows if r.outcome == host.SENT and r.source == source]
    replies = [r for r in matched if r["source"] == source]
    require(len(published) == int(sent), "diagnostic publication")
    require(
        len(commands) == len(replies) <= len(published), "diagnostic command coverage"
    )
    result = {
        "followup_source": source,
        "followup_status": "unused" if sent else "missing",
        "followup_tick": None,
        "followup_age_us": None,
    }
    if commands:
        command, reply = commands[0], replies[0]
        require(
            published[0].ordinal < command.ordinal == reply["host_order"]
            and published[0].sample_us == command.sample_us
            and command.command == reply["command"],
            "diagnostic command identity",
        )
        result.update(
            followup_status="overwritten" if reply["overwritten"] else "taken",
            followup_tick=reply["tick"],
            followup_age_us=reply["adopt_age_us"],
        )
    return result


def ages(ticks, summary):
    old = []
    new = []
    prior = None
    for _, seq, _, check, batch, _, stamp, _, active in ticks:
        if not active:
            continue
        if prior is not None:
            require(prior <= check, "bad prior sample")
            old.append((seq, check - prior))
        if batch:
            require(0 < stamp <= check, "bad incoming sample")
            prior = stamp
            new.append((seq, check - stamp))
    require(
        max(v for _, v in old) == summary[4]
        and sum(v >= 75000 for _, v in old) == summary[6]
        and max(v for _, v in new) == summary[5]
        and sum(v >= 75000 for _, v in new) == summary[7],
        "age mismatch",
    )
    return [v for seq, v in old if seq <= 3063], [v for seq, v in new if seq <= 3063]


def check_capture(board, blocks, receipt, raw, rate):
    """Use the existing per-trial identity. This is not authentication."""
    bounds = (0, 142, 1878, 3104, 3118)
    if len(blocks) == 5:
        bounds += (3118 + len(blocks[4]),)
    require(len(board) == 4 * bounds[-1], "board length")
    words = struct.unpack(f"<{bounds[-1]}I", board)
    for block, offset, limit in zip(blocks, bounds[:-1], bounds[1:], strict=True):
        require(
            len(block) <= limit - offset
            and tuple(block) == words[offset : offset + len(block)],
            "different board capture",
        )
    marker = blocks[3]
    require(
        len(marker) == 14
        and marker[0] == 0x4D324231
        and marker[8] == 2999
        and struct.pack("<4I", *marker[1:5]).hex() == receipt["tag"],
        "capture identity",
    )
    require(
        marker[9] == blocks[1][3] and marker[10:] == [rate, rate, 0, 0], "baud evidence"
    )
    require(
        raw.startswith(b"M2H2")
        and hashlib.sha256(raw).hexdigest() == receipt["host"]["sha256"],
        "host identity",
    )


def verify_startup(seed, reply, tag):
    """Compare a synthetic pre-launch input with the actual Bridge reply."""
    if __package__:
        from . import m2_readout
    else:
        import m2_readout
    startup = seed[:16]
    require(
        len(seed) == 32 and startup != seed[16:] and startup != tag, "startup input"
    )
    require(
        reply == m2_readout.binding_bytes(tag, startup=startup, with_stages="link"),
        "startup binding",
    )
    return startup


def capture_files(folder, data):
    # Hash and review the same immutable bytes. Do not generate a new
    # manifest for an older trial or accept a partial digest set.
    names = ("pace.log", "router.log", "mcu.csv", "host.bin", "board.bin")
    if "decode_trace" in data:
        require(data["decode_trace"] is True and "tail_policy" in data
                and data.get("router_pair") is True, "decode mode")
        names += ("mcu.csv.decode",)
    if "ingress" in data or "flush_main" in data:
        require(
            data.get("ingress") is True
            and type(data.get("flush_main")) is bool
            and all(
                data.get(key) is True
                for key in ("incident", "queue_trace", "shadow_load")
            )
            and not any(
                k in data for k in ("sustain", "sensor_replay", "pool_diagnostic")
            )
            and data.get("method") == "duck_state",
            "ingress mode",
        )
        names += ("ingress.csv",)
    if "prewrite" in data:
        require(data.get("router_pair") is True and data.get("socket_trace") is True
                and data["prewrite"] in ("observe", "recheck")
                and not any(k in data for k in ("spacing", "echo_gate", "queue_trace")),
                "prewrite mode")
        names += ("prewrite.json",)
    if "socket_trace" in data:
        require(
            data["socket_trace"] is True
            and (data.get("queue_trace") is True or "prewrite" in data)
            and "sustain" not in data,
            "socket trace flag",
        )
        names += ("socket.json",)
    if "queue_trace" in data:
        require(data["queue_trace"] is True, "queue trace flag")
        names += ("queue.json",)
    if "shadow_load" in data:
        require(data["shadow_load"] is True, "shadow flag")
        names += shadow.FILES
    if "sensor_replay" in data:
        require(
            data["sensor_replay"] is True and data.get("shadow_load") is True,
            "sensor replay flag",
        )
        names += ("sensors.bin",)
    if "sustain" in data:
        require(
            data.get("shadow_load") is True and data.get("queue_trace") is True,
            "sustained load",
        )
        names += ("events.bin",)
    if "gap_trace" in data:
        require(data.get("ingress") or data.get("sustain"), "gap trace mode")
        names += ("pace.gaps", "peer.gaps")
    if "retry_trace" in data:
        require(data["retry_trace"] is True, "retry trace mode")
        names += ("mcu.csv.retry",)
    if "segment_refresh_ms" in data:
        require(
            data["segment_refresh_ms"] == 880
            and data.get("segment_trace") is True
            and "segment_warmup_ms" not in data,
            "refresh trace mode",
        )
    if "observer_process" in data:
        require(
            data["observer_process"] in ("complete", "partial")
            and data.get("router_observer") is True
            and data.get("router_timing") is True,
            "observer process",
        )
        if data["observer_process"] == "partial":
            require(
                "router_history" not in data
                and not any(
                    (folder / k).exists() for k in ("history.bin", "history.json")
                ),
                "partial history files",
            )
    if "router_observer" in data:
        require(
            data["router_observer"] is True and data.get("history_preflight") is True,
            "observer mode",
        )
        names += ("observer.json",)
    if "history_preflight" in data:
        require(
            data["history_preflight"] is True
            and (
                data.get("router_history") is True
                or data.get("observer_process") == "partial"
            ),
            "Router preflight mode",
        )
    if "router_history" in data:
        require(
            data["router_history"] is True and data.get("router_timing") is True,
            "Router history mode",
        )
        names += ("history.bin", "history.json")
    if "router_timing" in data:
        require(
            data["router_timing"] is True and data.get("router_pair") is True,
            "Router timing mode",
        )
        names += ("router.bin",)
    if "router_pair" in data:
        require(
            data["router_pair"] is True
            and data.get("startup_trace") is True
            and not data.get("incident"),
            "pair mode",
        )
        names += ("before.json", "after.json", "joint.json", "blocks.json")
    if "startup_trace" in data:
        require(
            data["startup_trace"] is True and data.get("link_trace") is True,
            "startup mode",
        )
        names += ("startup.bin", "binding.bin")
    if "link_trace" in data:
        require(
            data["link_trace"] is True and data.get("handshake_trace") is True,
            "link mode",
        )
        names += ("board.bin.link",)
    if "handshake_trace" in data:
        require(
            data["handshake_trace"] is True and data.get("segment_trace") is True,
            "handshake mode",
        )
    if "segment_trace" in data:
        require(
            data["segment_trace"] is True
            and data.get("ack_trace") is True
            and "retry_trace" not in data,
            "segment trace mode",
        )
        names += ("board.bin.segments",)
    if "ack_trace" in data:
        require(
            data["ack_trace"] is True
            and (data.get("retry_trace") is True or data.get("segment_trace") is True),
            "ACK trace mode",
        )
        names += ("mcu.csv.ack",)
    if "spacing" in data:
        require(data.get("router_pair") is True and "echo_gate" not in data
                and data["spacing"] in ("decision", "return"), "spacing mode")
        names += ("spacing.json",)
    digests = data.get("trace_sha256")
    require(
        isinstance(digests, dict) and set(digests) == set(names),
        "missing capture manifest",
    )
    files = {}
    for name in names:
        files[name] = (folder / name).read_bytes()
        require(
            hashlib.sha256(files[name]).hexdigest() == digests[name],
            "different trial: " + name,
        )
    if "retry_trace" in data:
        import m2_retry_trace

        m2_retry_trace.review(files["mcu.csv"], files["mcu.csv.retry"])
    return files


def check_handlers(data, expected, events, queue_raw=None, *, last=3063):
    handlers = [v for v in data["handlers"] if 3000 <= v[0] <= last]
    require([(i, t) for i, t, _, _ in handlers] == expected, "handler coverage")
    if data["case"] == "handler":
        ((_, _, begin, end),) = [v for v in handlers if v[0] == data["trigger_seq"]]
        require(end - begin >= data["stall_ms"] * 10**6, "missing handler delay")
    received = [
        e for e in events if e.outcome == host.PUBLISHED and 3000 <= e.source <= last
    ]
    require(
        [(e.source, e.sample_us) for e in received] == expected,
        "state publication mismatch",
    )
    # receive() holds gate through publication, including lock release.
    previous = 0
    for (_, _, begin, end), event in zip(handlers, received, strict=True):
        require(
            type(begin) is int
            and type(end) is int
            and previous <= begin <= end <= event.requested,
            "handler timing",
        )
        previous = event.release_hi

    if queue_raw is None:
        return {}
    rows = json.loads(queue_raw)
    require(isinstance(rows, list) and len(rows) == len(handlers) > 0, "queue coverage")
    submitted_last = released_last = data["clocks"]["start"]
    waits = []
    for row, handler, event in zip(rows, handlers, received, strict=True):
        require(isinstance(row, list) and len(row) == 6, "queue record")
        method, seq, sample, submitted, started, accepted = row
        require(
            method == data["method"]
            and type(seq) is int
            and type(sample) is int
            and (seq, sample) == (event.source, event.sample_us)
            and accepted is True,
            "queue publication mismatch",
        )
        require(
            type(submitted) is int
            and type(started) is int
            and submitted_last <= submitted <= started <= handler[2]
            and released_last <= started
            and event.release_hi <= data["clocks"]["stop"],
            "queue timing",
        )
        submitted_last, released_last = submitted, event.release_hi
        waits.append((started - submitted, seq))
    peak, source = max(waits)
    return {
        "queue_count": len(waits),
        "queue_max_us": peak / 1000,
        "queue_peak_seq": source,
        "queue_ge_10ms": sum(delay >= 10_000_000 for delay, _ in waits),
    }


def wire_overlap(data, pace, segments, confirmed, waiting, trigger):
    if data["case"] not in ("up", "down"):
        return []
    ((begin, end),) = re.findall(r"wire_pause \S+ start_ns=(\d+) end_ns=(\d+)", pace)
    frames = segments if data["case"] == "up" else confirmed
    start, stop = int(begin), int(end)

    def held(frame):
        return start <= frame.first_in <= frame.last_in < stop <= frame.first_out

    require(not trigger.reason, "missing wire trigger packet")
    first = trigger.acknowledged + trigger.queued
    require(held(frames[first]), "wire pulse missed trigger")
    return [i for i in sorted(waiting) if held(frames[i])]


def check_incident(blocks, raw, events, joint):
    attempts = window.decode(blocks[1], blocks[0])["attempts"]
    records = incident.decode(blocks[4], blocks[3], attempts, consume.decode(blocks[2]))
    require(records["final_tick"] == 3063, "wrong incident window")
    observed = {t[1]: t for t in events["tick"]}
    for r in records["rows"]:
        # This fixture, unlike the staged firmware, has no UART. Off-call
        # timestamps must be the documented placeholders at sample time.
        require(
            observed[r.seq]
            == (r.start, r.seq, r.sample, r.check, r.batch, r.command, r.source, 1, 1)
            and r.off_begin == r.off_end == r.sample,
            "different incident tick",
        )
    paired = incident.correlate(host.decode(raw), records)
    joint["incident"] = paired
    return {
        "incident_trigger": records["trigger"],
        "incident_bits": records["cause"],
        "incident_rows": len(records["rows"]),
        "incident_selected": len(paired["selected"]),
        "incident_unseen": len(paired["unseen"]),
    }


def observer_takes(lines):
    """Replay the private peer's receive batches including stop supersession."""
    pending, taken, received, samples = [], set(), [], set()
    stopped = False
    superseded = set()
    for kind, *fields in csv.reader(lines):
        if kind not in ("rx", "stop", "tick"):
            continue
        require(not stopped, "traffic after terminal")
        row = tuple(map(int, fields))
        if kind == "rx":
            at, command, sample, depth = row
            require(depth == len(pending), "observer pending depth")
            pending.append((at, command, sample))
            received.append((command, sample))
            continue
        if kind == "stop":
            at, command, size = row
            source = 0
            stopped = True
            require(pending, "empty terminal")
            superseded = {(seq, stamp) for _, seq, stamp in pending[:-1]}
        else:
            at, seq, sample, _, size, command, source, _, _ = row
            samples.add((seq, sample))
            require(bool(source) == bool(pending), "observer take source")
        require(size == len(pending), "observer batch")
        if pending:
            latest, last, stamp = pending[-1]
            require(
                at >= latest and (command, source) == (last, stamp), "observer latest"
            )
            if not stopped:
                taken.add((command, source))
            pending.clear()
        else:
            require(not command, "observer stale command")
    require(stopped, "missing terminal")
    return received, samples, taken, superseded


def check_process(note, mode, files):
    """Recompute the sparse request from the peer log, including retry attempts."""
    if __package__:
        from . import m2_router_timing as timing
        from . import m2_stream_observer as reader
    else:
        import m2_router_timing as timing
        import m2_stream_observer as reader

    require(
        mode in ("partial", "complete") and note["mode"] == mode,
        "observer process mode",
    )
    require(
        all(type(note[k]) is int and note[k] > 0 for k in ("pid", "parent"))
        and note["pid"] != note["parent"],
        "observer PID",
    )
    before = json.loads(files["before.json"])
    timing.check_preflight(before)
    need = set()
    for row in csv.reader(files["mcu.csv"].decode().splitlines()):
        if row[0] != "try":
            continue
        a = Attempt(*map(int, row[1:]))
        if 3000 <= a.seq <= 3063 and (a.reason == 3 or a.index > 1):
            require(
                0 <= a.sent <= 4 and 0 <= a.acknowledged < 2**32 - a.sent,
                "observer span",
            )
            need.update(range(max(1, a.acknowledged), a.acknowledged + a.sent + 1))
    key = struct.pack(f"<{len(need)}I", *sorted(need)).hex()
    require(note["requested"] == key, "observer request")
    if mode == "complete":
        require(note["exit"] == 0 and "prefix" not in note, "observer completion")
        return
    require(
        note["exit"] == reader.EXIT
        and "history.bin" not in files
        and "history.json" not in files,
        "partial history promoted",
    )
    prefix = bytes.fromhex(note["prefix"])
    reader.check_prefix(prefix)
    # This pinned Go fixture emits m2_ack_v2 first. Only a fragment of the
    # M2A2 header is visible. Never decode or attribute individual rows here.
    length = 64 * (len(need) + 1)
    size = struct.pack(">BH", 0xC5, length) if length > 255 else bytes([0xC4, length])
    head = bytes.fromhex(before[timing.PREFLIGHT])
    expected = b"\x94\x01\x02\xc0\x88\xa9m2_ack_v2" + size + head[:16]
    require(prefix == expected[: reader.PREFIX], "different observer response")


def check_observer(files, data):
    """Offline private relay only. Keep host and simulated MCU clocks separate."""
    if __package__:
        from . import m2_router_pair as pair
    else:
        import m2_router_pair as pair

    note = json.loads(files["observer.json"])
    closed, checked = note["closed_ns"], note["checked_ns"]
    clocks = data["clocks"]
    require(
        type(closed) is int
        and type(checked) is int
        and clocks["end"] <= closed < checked <= clocks["stop"],
        "observer interval",
    )
    # The application read the full trace, the observer then read selected
    # rows. These snapshots can have identical counters but cannot regress.
    mode = data.get("observer_process")
    require(("process" in note) == bool(mode), "observer process mismatch")
    if mode:
        check_process(note["process"], mode, files)
    full = json.loads(files["after.json"])
    selected = full if mode == "partial" else json.loads(files["history.json"])
    origin, start = pair.snapshot(full)
    finish, end = pair.snapshot(selected)
    require(
        origin == finish and all(a <= b for a, b in zip(start, end, strict=True)),
        "observer snapshot order",
    )
    pair.bracket(selected, note["app_after_close"])

    raw = files["host.bin"]
    require(raw[:4] == b"M2H2", "observer requires stopped host")
    rows = host.decode(raw)
    stop = host.Stop(*host.FOOT.unpack_from(raw, len(raw) - host.FOOT.size))
    require(clocks["stop"] <= stop.requested <= clocks["returned"], "observer stop")
    received = [
        (r.source, r.sample_us)
        for r in rows
        if r.outcome == host.PUBLISHED and checked < r.requested < clocks["stop"]
    ]
    sent = [
        r
        for r in rows
        if r.outcome == host.SENT and checked < r.rx_ns <= r.begin < clocks["stop"]
    ]
    peer_rx, samples, taken, superseded = observer_takes(
        files["mcu.csv"].decode().splitlines()
    )
    require(
        received
        and sent
        and set(received) <= samples
        and {(r.source, r.sample_us) for r in sent} <= set(received),
        "no fresh duplex traffic",
    )
    require(
        peer_rx
        == [(r.command, r.sample_us) for r in rows if r.outcome == host.SENT]
        + [(stop.command, 0)],
        "observer command sequence",
    )
    count = sum((r.command, r.sample_us) in taken for r in sent)
    require(count, "no post-close take")
    covered = sum((r.command, r.sample_us) in superseded for r in sent)
    return {
        **(
            {"observer_exit": mode, "observer_history_verified": mode == "complete"}
            if mode
            else {}
        ),
        "post_close_feedback": len(received),
        "post_close_commands": len(sent),
        "post_close_taken": count,
        "post_close_superseded_by_stop": covered,
        "post_close_superseded_by_command": len(sent) - count - covered,
    }


def review(folder, *, inputs=None):
    data = json.loads((folder / "read.json").read_text())
    require(
        "sustain" not in data
        and data["status"] == "complete"
        and data["trace_ok"]
        and data["pacer_exit"] == 0,
        "incomplete capture",
    )
    captured = capture_files(folder, data)
    pace = captured["pace.log"].decode()
    router = captured["router.log"].decode()
    require(
        re.findall(r"pace rate=(\d+) elapsed_ms=\S+ status=0", pace)
        == [str(data["rate"])],
        "pacer rate/status",
    )
    if data.get("router_pair"):
        if __package__:
            from . import m2_router_pair
        else:
            import m2_router_pair
        # Main Router has no internal per-segment ACK overlay.
        require(inputs is None, "no per-segment ACK review for main Router")
        result = m2_router_pair.simulation(captured, data)
        if data.get("router_observer"):
            result.update(check_observer(captured, data))
        return result
    stats = {"log": router, "rate": data["rate"]}
    segments, confirmed = pair_frames(pace.splitlines(), stats)
    events = defaultdict(list)
    for kind, *fields in csv.reader(captured["mcu.csv"].decode().splitlines()):
        events[kind].append(tuple(map(int, fields)))
    if "pick_order" in data or events.get("pick_order") or "route,read," in router:
        require(
            data.get("pick_order") in ("early", "original")
            and data.get("socket_trace") is True
            and data.get("segment_trace") is True
            and "route,read," in router
            and len(events["pick_order"]) == 64,
            "private order trace",
        )
        detail_order = data["pick_order"]
    else:
        detail_order = None
    backlog = clock_checks(data, events, pace, router)
    (summary,) = events["summary"]
    require(summary[15] == data["rate"] and not any(summary[12:15]), "transport errors")
    blocks = json.loads((folder / "blocks.json").read_text())
    groups = match_attempts(events, blocks, data["method"])
    raw = captured["host.bin"]
    require(raw == (folder / "verified.bin").read_bytes(), "different host capture")
    receipt = json.loads((folder / "joint.json").read_text())
    check_capture(captured["board.bin"], blocks, receipt, raw, data["rate"])
    joint = consume.correlate(raw, blocks[2])
    require(data.get("incident", False) is (len(blocks) == 5), "incident capture mode")
    detail = check_incident(blocks, raw, events, joint) if len(blocks) == 5 else {}
    require(joint == receipt["join"], "joint mismatch")
    old, new = ages(events["tick"], summary)
    require(
        len(new) == sum(not row["overwritten"] for row in joint["matched"]),
        "take count",
    )
    if data.get("ack_trace"):
        if __package__:
            from . import m2_ack_path
        else:
            import m2_ack_path
        path = m2_ack_path.align(
            captured,
            segments,
            confirmed,
            [Attempt(*a) for a in events["try"]],
            pause_ms=data["stall_ms"] if data["case"] == "ackwrite" else 0,
        )
        if data.get("segment_trace"):
            if __package__:
                from . import m2_segment_reader
            else:
                import m2_segment_reader
            startup = None
            if data.get("startup_trace"):
                startup = verify_startup(
                    captured["startup.bin"],
                    captured["binding.bin"],
                    bytes.fromhex(receipt["tag"]),
                )
                detail["simulated_startup_matches"] = True
            rows = m2_segment_reader.review(
                captured, blocks, events, path, startup=startup
            )
            detail["segment_rows"] = len(rows)
            if data.get("handshake_trace") or any(
                line.startswith("hello,") for line in pace.splitlines()
            ):
                if __package__:
                    from . import m2_handshake
                else:
                    import m2_handshake
                ids = m2_handshake.compare(pace, router, data["rate"])
                detail["handshake_matches_router"] = True
                detail["mcu_link_snapshots"] = sum(
                    row["snapshot"] is not None for row in rows
                )
                if data.get("link_trace"):
                    if __package__:
                        from . import m2_link_reader
                    else:
                        import m2_link_reader
                    blob = captured["board.bin.link"]
                    require(len(blob) == 4 * m2_link_reader.WORDS, "L1 length")
                    # Keep prior fixtures on their original tag-only check.
                    evidence = m2_link_reader.decode(
                        struct.unpack("<10I", blob),
                        blocks[3],
                        startup=startup
                        if startup is not None
                        else bytes.fromhex(receipt["tag"]),
                        link_ids=ids,
                    )
                    detail["mcu_lock_samples"] = evidence["lock_samples"]
                if inputs is not None:
                    inputs["wire_link_ids"] = ids
            if inputs is not None:
                inputs["segment_rows"] = rows
        detail.update(
            applied_segments=path["processed"], clock_span_ns=path["clock_span_ns"]
        )
        for stage in (
            "not_sent",
            "no_queue",
            "pre_pacer",
            "upstream",
            "go_write",
            "before_return",
            "on_return",
            "peer",
            "overlap",
        ):
            detail["blocked_" + stage] = sum(
                r["stage"] == stage for r in path["waiting"]
            )
        if inputs is not None:
            inputs["ack_path"] = path
    main = [g for (_, ch), g in groups.items() if not ch]
    aux = [g for (_, ch), g in groups.items() if ch]
    samples = {t[1]: t[2] for t in events["tick"]}
    expected = [(g[0].seq, samples[g[0].seq]) for g in main if not g[-1].reason]
    rows = host.decode(raw)
    queue = check_handlers(data, expected, rows, captured.get("queue.json"))
    if "socket.json" in captured:
        if __package__:
            from . import m2_socket_trace
        else:
            import m2_socket_trace
        require(raw[:4] == b"M2H2", "socket trace requires stop footer")
        writes = m2_socket_trace.decode(
            captured["socket.json"],
            (r for r in rows if r.outcome == host.SENT),
            host.Stop(*host.FOOT.unpack_from(raw, len(raw) - host.FOOT.size)),
        )
        if inputs is not None:
            inputs["writes"] = writes
    workload = (
        shadow_review.check(data, captured, rows) if data.get("shadow_load") else {}
    )
    frames = []
    for g in groups.values():
        a = g[-1]
        if a.reason:
            continue
        # Each successful notification enters the link as a whole, with
        # one or two fresh segments. No retransmission is allowed above.
        first = a.acknowledged + a.queued
        sizes = [min(256, a.size - i) for i in range(0, a.size, 256)]
        require(first + len(sizes) <= len(confirmed), "missing confirmation")
        require(
            [s.size for s in segments[first : first + len(sizes)]] == sizes,
            "wrong segment size",
        )
        frames.extend(range(first, first + len(sizes)))
    if "segment_refresh_ms" in data:
        if __package__:
            from . import m2_refresh_reader
        else:
            import m2_refresh_reader
        refresh = m2_refresh_reader.review(router, segments, frames)
        require(
            len(events["registered"]) >= 2
            and main[0][0].start < events["registered"][1][0] < main[-1][-1].end,
            "refresh window",
        )
        occupancy = m2_refresh_reader.occupancy(
            refresh, (a for group in main for a in group)
        )
        detail["refresh_segments"] = len(refresh)
        detail["refusals_with_refresh"] = len(occupancy)
        detail["refresh_at_head"] = sum(r["oldest"] for r in occupancy)
        if inputs is not None:
            inputs["refresh"] = refresh
            inputs["refresh_occupancy"] = occupancy
    else:
        require(frames == list(range(frames[0], frames[-1] + 1)), "segment gap")
    consumed = None
    trigger = groups[data["trigger_seq"], 0][-1]
    if data["case"] == "router":
        require(not trigger.reason, "missing router trigger packet")
        start = trigger.acknowledged + trigger.queued
        before = sum(f.size for f in segments[:start])
        (total,) = re.findall(r"router_pause .* read_B=(\d+) ", router)
        # A read already in progress may finish before the pulse is seen.
        # Report its true position relative to the target packet's first byte.
        consumed = int(total) - before
    # Pair the oldest emitted, outstanding segment of each primary refusal.
    blocked = [a for g in main for a in g if a.reason]
    waiting = {a.acknowledged for a in blocked if a.sent}
    require(not waiting or max(waiting) < len(confirmed), "unknown confirmation")
    overlap = wire_overlap(data, pace, segments, confirmed, waiting, trigger)
    if data.get("ingress"):
        observed, all_points = ingress.check(
            data, captured["ingress.csv"], pace.splitlines(), groups, segments
        )
        detail.update(
            flush_main=data["flush_main"],
            **{"trigger_" + key: v for key, v in observed.items()},
        )
        if inputs is not None:
            inputs["ingress"] = all_points
    if inputs is not None:
        inputs.update(data=data, files=captured, rows=rows, joint=joint)
    return {
        **({"pick_order": detail_order} if detail_order else {}),
        "rate": data["rate"],
        "case": data["case"],
        "size": main[0][0].size,
        "trigger": data["trigger_seq"],
        "hold": data["stall_ms"],
        "lost": 64 - len(expected),
        "rescued": sum(len(g) > 1 and not g[-1].reason for g in main),
        "refusals": len(blocked),
        "no_room": sum(not a.room for a in blocked),
        "queued_only": sum(a.queued > 0 and a.sent == 0 for a in blocked),
        "credit_limited": sum(a.credit < 4 and a.queued == 0 for a in blocked),
        "ack_pairs": len(waiting),
        "overlap_segments": " ".join(map(str, overlap)),
        "up_us": max((segments[i].residence for i in waiting), default=0) / 1000,
        "down_us": max((confirmed[i].residence for i in waiting), default=0) / 1000,
        "router_buffer_B": backlog,
        "aux_tries": len(aux),
        "aux_ok": sum(not g[-1].reason for g in aux),
        "aux_max_us": max((g[-1].end - g[0].start for g in aux), default=0),
        "previous_us": max(old),
        "expired": sum(age >= 75000 for age in old),
        "incoming_us": max(new),
        "incoming_expired": sum(age >= 75000 for age in new),
        "adopted": len(new),
        "overwritten": sum(m["overwritten"] for m in joint["matched"]),
        "missed": summary[1],
        "router_read_offset_B": consumed,
        "up_without_ack": stats["up_without_ack"],
        "down_without_ack": stats["down_without_ack"],
        **queue,
        **workload,
        **detail,
        "eligible_for_acceptance": False,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("trials", type=Path, nargs="+")
    args = parser.parse_args()
    results = [dict(trial=str(folder), **review(folder)) for folder in args.trials]
    writer = csv.DictWriter(
        sys.stdout, fieldnames=list(dict.fromkeys(k for row in results for k in row))
    )
    writer.writeheader()
    writer.writerows(results)


if __name__ == "__main__":
    main()
