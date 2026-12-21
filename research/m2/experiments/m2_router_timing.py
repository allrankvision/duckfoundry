"""Bounded Router acknowledgement evidence. Never subtract MCU and Go clocks.

Simulation only: use the common host steady clock of the pacer and C++ peer
to check delivery and application. A port Write return does not prove delivery.
"""

import json
import struct
from typing import NamedTuple

if __package__:
    from . import m2_router_pair as pair
else:
    import m2_router_pair as pair

require = pair.require
HEADER = struct.Struct("<4sIIIQQ32s")
ROW = struct.Struct("<8Q")


class Segment(NamedTuple):
    number: int
    size: int
    accepted: int
    through: int
    created: int
    start: int
    end: int
    credit: int


def read(bridge):
    """Call outside the control loop, once. Keep the response with its stats."""
    result = bridge.call("$/serial/stats", "m2_ack_v1", timeout=0.2)
    pair.snapshot(result)
    trace = result["m2_ack_v1"]
    require(
        type(trace) is bytes
        and HEADER.size < len(trace) <= HEADER.size + 1024 * ROW.size,
        "timing reply",
    )
    return result


HISTORY = 1 << 19


def requested(attempts):
    """Indices from validated M2G2 evidence, not all queued bytes."""
    require(len(attempts) <= 96, "attempt count")
    need = set()
    for a in attempts:
        state = a["snapshot"]
        if state is None:
            continue
        n, k = state["acknowledged"], state["sent"]
        require(
            type(n) is int and type(k) is int and 0 <= n <= n + k < 2**32 and k <= 4,
            "segment span",
        )
        need.update(range(max(1, n), n + k + 1))
    return sorted(need)


def read_history(bridge, before, attempts):
    """Read a single bounded subset after capture. No retries on missing evidence."""
    pair.snapshot(before)
    if PREFLIGHT in before:
        check_preflight(before)
    need = requested(attempts)
    key = struct.pack(f"<{len(need)}I", *need).hex()
    result = bridge.call("$/serial/stats", "m2_ack_v2", key, timeout=0.2)
    require(type(result) is dict and "m2_ack_v2" in result, "missing Router history")
    rows = decode(result["m2_ack_v2"], before, result, need=need)
    correlate(rows, attempts)
    return result


def _header(blob, sample, rate, ids, *, history):
    require(
        type(blob) is bytes and 64 <= len(blob) <= 65600 and len(blob) % 64 == 0,
        "timing length",
    )
    magic, mcu, router, baud, count, last, run = HEADER.unpack_from(blob)
    require(
        magic == (b"M2A1" if not history else b"M2A2")
        and (mcu, router) == ids
        and rate == baud
        and count == sample["current"]["rx_data_frames"]
        and run == sample["m2_pair_v1"]["run"].encode().ljust(32, b"\0"),
        "timing origin",
    )
    require(0 < last <= count < 2**32 and count - last <= 4, "timing tail")
    return count, last


PREFLIGHT = "m2_history_header_hex"


def check_preflight(before):
    """Only the zero-row M2A2 envelope is proven, never retention or row contents."""
    (_, _, rate, ids), _ = pair.snapshot(before)
    value = before.get(PREFLIGHT)
    require(
        type(value) is str
        and len(value) == 2 * HEADER.size
        and "m2_ack_v1" not in before
        and "m2_ack_v2" not in before,
        "missing or ambiguous history preflight",
    )
    blob = bytes.fromhex(value)
    require(blob.hex() == value, "noncanonical history preflight")
    return _header(blob, before, rate, ids, history=True)


def preflight(bridge):
    """Replace the initial stats call on a supplied channel. Never fall back."""
    reply = bridge.call("$/serial/stats", "m2_ack_v2", "", timeout=0.2)
    require(
        type(reply) is dict
        and PREFLIGHT not in reply
        and type(reply.get("m2_ack_v2")) is bytes
        and len(reply["m2_ack_v2"]) == HEADER.size,
        "missing Router history header",
    )
    before = reply.copy()
    before[PREFLIGHT] = before.pop("m2_ack_v2").hex()
    check_preflight(before)
    return before


def decode(blob, before, after, *, need=None):
    rate, ids = pair.bracket(before, after)
    count, last = _header(blob, after, rate, ids, history=need is not None)
    completed = 0
    if PREFLIGHT in before:
        _, completed = check_preflight(before)
        require(last >= completed, "Router history regressed")
    if need is None:
        first = max(1, count - 1023)
        require(first <= last, "timing coverage")
        need = range(first, last + 1)
    else:
        require(
            len(need) <= 480
            and all(
                type(n) is int and max(1, last - HISTORY + 1) <= n <= last for n in need
            )
            and list(need) == sorted(set(need)),
            "history coverage",
        )
    require(len(blob) == 64 * (1 + len(need)), "timing coverage")
    rows = {}
    prev = None
    for i, values in zip(need, ROW.iter_unpack(blob[64:]), strict=True):
        r = Segment(*values)
        require(
            r.number == i
            and 1 <= r.size <= 256
            and i <= r.through <= min(i + 3, last)
            and 0 < r.accepted <= r.created <= r.start <= r.end
            and r.credit <= 8,
            "timing fields",
        )
        # The Router publishes a cumulative group and its completed index
        # under the same lock. No group can straddle an observed boundary.
        require(not i <= completed < r.through, "ACK crosses preflight boundary")
        if prev is not None:
            require(prev.accepted <= r.accepted, "receive order")
            if prev.through >= i:
                require(prev[3:] == r[3:], "split cumulative ACK")
            else:
                require(
                    prev.end <= r.created and prev.created <= r.accepted, "ACK order"
                )
        rows[i] = r
        prev = r
    return rows


def history_coverage(blob, before, after, need):
    """Validated sparse rows and remaining committed slots, never a time estimate."""
    require(need is not None, "sparse history required")
    rows = decode(blob, before, after, need=need)
    _, _, _, _, count, last, _ = HEADER.unpack_from(blob)
    oldest = min(rows, default=None)
    return rows, {
        "completed": last,
        "pending": count - last,
        "first_possible": max(1, last - HISTORY + 1),
        "oldest_requested": oldest,
        "commits_before_overwrite": None
        if oldest is None
        else HISTORY - 1 - (last - oldest),
        "first_overwrite_at": None if oldest is None else oldest + HISTORY,
        "requested_rows": len(rows),
    }


def _sent_span(rows, first, count):
    """Router clock only. The final ACK may also cover later segments."""
    require(1 <= count <= 4, "invalid outstanding span")
    sent = [rows[i] for i in range(first, first + count)]
    groups = []
    for row in sent:
        if groups and groups[-1]["through"] == row.through:
            continue
        groups.append({
            "first_observed": row.number,
            "through": row.through,
            "credit": row.credit,
            "accept_to_ack_ns": row.created - row.accepted,
            "ack_to_write_ns": row.start - row.created,
            "write_ns": row.end - row.start,
        })
    return {
        "last_segment": sent[-1].number,
        "bytes": sum(row.size for row in sent),
        "first_accept_to_last_write_end_ns": sent[-1].end - sent[0].accepted,
        "acks": groups,
    }


def correlate(rows, attempts):
    """Only match unwrapped segment indices actually sent on this session."""
    waiting = []
    for a in attempts:
        snap = a["snapshot"]
        if snap is None:
            if not a["channel"] and a["reason"]:
                waiting.append(
                    {"seq": a["seq"], "attempt": a["index"], "state": "unknown"}
                )
            continue
        n = snap["acknowledged"]
        if n:
            require(n in rows and rows[n].through == n, "missing prior confirmation")
        require(
            all(i in rows for i in range(n + 1, n + 1 + snap["sent"])),
            "missing sent segment",
        )
        if not a["channel"] and a["reason"]:
            if not snap["sent"]:
                waiting.append(
                    {
                        "seq": a["seq"],
                        "attempt": a["index"],
                        "state": "queued_only" if snap["queued"] else "empty",
                    }
                )
                continue
            require(a["oldest_sent"] == n + 1, "wrong sent prefix")
            r = rows[n + 1]
            waiting.append(
                {
                    "seq": a["seq"],
                    "attempt": a["index"],
                    "state": "sent",
                    "segment": r.number,
                    "sent_span": _sent_span(rows, n + 1, snap["sent"]),
                    "through": r.through,
                    "accept_to_ack_ns": r.created - r.accepted,
                    "ack_to_write_ns": r.start - r.created,
                    "write_ns": r.end - r.start,
                }
            )
    return waiting


def collect_stopped(bridge, path, tag, boot, *, startup, before):
    """On a separately authorized stats channel, only after stop and archive validation.

    The caller retains this result with the original before-sample and archive.
    The archive is rechecked on review. Never attempt a second binding or stop.
    """
    from pathlib import Path

    (_, _, rate, ids), _ = pair.snapshot(before)
    report = pair.frozen(Path(path).read_bytes(), tag, boot, startup, rate, ids)
    return read_history(bridge, before, report["segments"])


def review_stopped(path, tag, boot, *, startup, before, after):
    report = pair.review_stopped(
        path, tag, boot, startup=startup, before=before, after=after
    )
    return attach(report, before, after)


def attach(report, before, after):
    """Join a validated capture with the matching bracket and timing data."""
    report = report.copy()
    report.pop("router_retention", None)
    if "m2_ack_v2" in after:
        require("m2_ack_v1" not in after, "mixed Router history modes")
        rows, report["router_retention"] = history_coverage(
            after["m2_ack_v2"], before, after, requested(report["segments"])
        )
    else:
        rows = decode(after["m2_ack_v1"], before, after)
    report["router_history_header_checked"] = PREFLIGHT in before
    report["router_waiting"] = correlate(rows, report["segments"])
    return report


def simulation(files, data, attempts):
    if __package__:
        from . import m2_ack_path as ack
        from . import m2_segment_reader as segments
        from . import m2_stream_review as stream
    else:
        import m2_ack_path as ack
        import m2_segment_reader as segments
        import m2_stream_review as stream
    rows = decode(
        files["router.bin"],
        json.loads(files["before.json"]),
        json.loads(files["after.json"]),
    )
    waiting = correlate(rows, attempts)
    up, back = stream.pair_frames(files["pace.log"].decode().splitlines())
    wire = ack.records(files["pace.log"], {"epoch"})
    peer = ack.records(files["mcu.csv.ack"], {"applied_count", "applied"})
    ((origin,),) = wire["epoch"]
    ((count, zero),) = peer["applied_count"]
    require(
        len(peer["applied"]) == count and origin > 0 and zero > 0, "application counts"
    )
    timeline = []
    for total, width, t in peer["applied"]:
        require(
            1 <= width <= 4
            and total == len(timeline) + width
            and total <= len(back)
            and (not timeline or timeline[-1]["applied_ns"] <= t),
            "application order",
        )
        for n in range(total - width + 1, total + 1):
            f = back[n - 1]
            require(
                f == back[total - 1]
                and total % 256 == f.ack
                and t >= origin + f.first_out,
                "wire prefix",
            )
            timeline.append({"segment": n, "ack_through": total, "applied_ns": t})
    require(len(timeline) >= max(rows), "incomplete peer prefix")
    for n, r in rows.items():
        f = back[n - 1]
        require(
            r.size == up[n - 1].size
            and r.through == timeline[n - 1]["ack_through"]
            and r.credit == f.credit,
            "wrong Router segment",
        )
    segments.match(attempts, {"segments": timeline, "waiting": waiting}, zero)
    hits = [r for r in waiting if "segment" in r]

    def peak(fn):
        if not hits:
            return None
        return round(max(fn(r, r["segment"] - 1) for r in hits) / 1e6, 3)

    result = {
        "confirmed_segments": len(rows),
        "waiting_attempts": len(hits),
        "queued_only": sum(r["state"] == "queued_only" for r in waiting),
        "other_attempts": sum(r["state"] in ("unknown", "empty") for r in waiting),
        "up_ms": peak(lambda r, i: up[i].residence),
        "accept_to_ack_ms": peak(lambda r, i: r["accept_to_ack_ns"]),
        "ack_to_write_ms": peak(lambda r, i: r["ack_to_write_ns"]),
        "write_ms": peak(lambda r, i: r["write_ns"]),
        "down_ms": peak(lambda r, i: back[i].residence),
        "after_delivery_min_ms": peak(
            lambda r, i: max(0, timeline[i]["applied_ns"] - origin - back[i].last_out)
        ),
    }
    if data.get("router_history"):
        before = json.loads(files["before.json"])
        require(
            (PREFLIGHT in before) == (data.get("history_preflight") is True),
            "missing history preflight",
        )
        if PREFLIGHT in before:
            check_preflight(before)
            result["router_history_header_checked"] = True
        selected = decode(
            files["history.bin"],
            json.loads(files["before.json"]),
            json.loads(files["history.json"]),
            need=requested(attempts),
        )
        require(
            all(rows.get(n) == r for n, r in selected.items()),
            "history differs from short trace",
        )
        result["history_rows"] = len(selected)
    if data["case"] == "ackwrite":
        require(
            hits
            and max(r["ack_to_write_ns"] for r in hits) >= data["stall_ms"] * 1000000,
            "missing write pause",
        )
    return result
