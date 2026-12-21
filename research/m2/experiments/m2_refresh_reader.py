"""First route refresh only, on a fresh simulated DISARM connection."""

import itertools

if __package__:
    from .m2_host_timing import require
else:
    from m2_host_timing import require

ROUTES = (
    "duck_command",
    "duck_posture_status",
    "duck_m2_read",
    "duck_m2_tag",
    "duck_m2_page",
    "duck_cal",
    "duck_servo",
    "duck_tof",
    "duck_show_ip",
)


def request(number, name):
    # Canonical MsgPack emitted by tryRegister for these small IDs.
    return (
        b"\x94\x00"
        + bytes([number])
        + b"\xaa$/register\x91"
        + bytes([0xA0 + len(name)])
        + name.encode("ascii")
    )


def payloads(router, segments):
    """The relay prints bytes immediately before the corresponding accepted row."""
    out = {}
    count = 0
    pending = None
    for line in router.splitlines():
        fields = line.split(",")
        if fields[0] == "shortdata":
            _, ordinal, encoded = fields
            require(
                pending is None and ordinal == str(count + 1), "wrong payload ordinal"
            )
            pending = bytes.fromhex(encoded)
            require(pending.hex() == encoded, "bad payload encoding")
            continue
        if fields[0] != "accepted":
            require(pending is None, "unpaired payload")
            continue
        require(count < len(segments), "extra receipt")
        f = segments[count]
        require(fields[1:3] == [str(count % 256), str(f.size)], "receipt order")
        if f.size <= 64:
            require(
                pending is not None and len(pending) == f.size, "missing short payload"
            )
            out[count] = pending
        else:
            require(pending is None, "unexpected long payload")
        pending = None
        count += 1
    require(count == len(segments) and pending is None, "receipt coverage")
    return out


def review(router, segments, frames):
    data = payloads(router, segments)
    require(
        frames
        and frames[0] > 10
        and frames[-1] < len(segments)
        and all(a < b for a, b in itertools.pairwise(frames)),
        "report order",
    )
    for i, name in enumerate(ROUTES):
        require(data.get(i + 2) == request(i + 1, name), "wrong boot registration")
    business = set(frames)
    gaps = [i for i in range(frames[0], frames[-1] + 1) if i not in business]
    require(len(gaps) == len(ROUTES), "incomplete refresh")
    rows = []
    for number, (i, name) in enumerate(zip(gaps, ROUTES, strict=True), 10):
        require(data.get(i) == request(number, name), "unknown inserted segment")
        rows.append({"segment": i + 1, "request": number, "route": name})
    require(
        not any(data.get(i, b"")[3:14] == b"\xaa$/register" for i in business),
        "registration on report",
    )
    return rows


def occupancy(refresh, attempts):
    """Count main refusals with registration in the queue, not causal attribution."""
    by_segment = {r["segment"]: r["route"] for r in refresh}
    result = []
    for a in attempts:
        if a.channel or a.reason != 3:
            continue
        start = a.acknowledged + 1
        queued = [i for i in range(start, start + a.queued) if i in by_segment]
        if queued:
            # Static capacity bound only. Do not predict the ACK or schedule
            # that a different send policy would have produced.
            slots = min(4, a.credit) - a.queued
            require(a.room == max(0, slots) * 256 and a.room < a.size, "room model")
            result.append(
                {
                    "seq": a.seq,
                    "attempt": a.index,
                    "segments": queued,
                    "size": a.size,
                    "room": a.room,
                    "room_without_registration": max(0, slots + len(queued)) * 256,
                    "sent": [i for i in queued if i < start + a.sent],
                    "oldest": start in queued,
                    "routes": [by_segment[i] for i in queued],
                }
            )
    return result
