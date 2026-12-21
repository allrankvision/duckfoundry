"""Short AF_UNIX DISARM experiment only. No motion or device interface."""

import argparse
import csv
import json
import tempfile
import zlib
from pathlib import Path

import m2_last_pick as last
import m2_pick_path as path

require = last.require


def route(files, commands):
    # Other clients issue bind and page requests on separate sockets.
    # Require a full, distinct 98-byte chunk at BOTH router boundaries.
    # Reject rather than infer an unobserved split, merge, or substitution.
    checks = []
    for _, _, size, text in json.loads(files["socket.json"]):
        packet = bytes.fromhex(text)
        if packet.startswith(b"\x93\x02\xacduck_command"):
            require(len(packet) == size == 98, "split command")
            checks.append(zlib.crc32(packet))
    require(len(checks) == len(commands) == len(set(checks)) > 0, "command identity")
    reads = []
    writes = []
    for r in csv.reader(files["router.log"].decode().splitlines()):
        if not r or r[0] != "route":
            continue
        _, direction, *fields = r
        start, end, n, crc = map(int, fields)
        require(
            direction in ("read", "write") and 0 <= start <= end and n > 0,
            "route trace",
        )
        if n == 98:
            (reads if direction == "read" else writes).append((start, end, crc))
    require(len(reads) == len(writes) == len(commands), "route coverage")
    result = {}
    previous = 0
    for cmd, crc, (zero, read, a), (begin, end, b) in zip(
        commands, checks, reads, writes, strict=True
    ):
        require(
            a == b == crc and zero == 0 and previous <= read <= begin <= end,
            "route order",
        )
        result[cmd] = [begin - read, end - begin]
        previous = end
    return result


def updates(order, events, rows):
    require(
        order in ("original", "early") and len(events) == len(rows) == 64,
        "order coverage",
    )
    used = []
    previous = 0
    for tick, (event, row) in enumerate(zip(events, rows, strict=True), 3000):
        seq, at, size, pending, attempt, end, ready = event
        start, pick, sample, check, batch = row
        require(
            tick == seq
            and 0 <= at <= end <= start <= pick
            and size >= 0
            and pending >= 0
            and attempt == int(order == "early" and size == 98 and not pending)
            and ready == len(batch)
            and at >= previous,
            "order tick",
        )
        require(
            all(p[0] <= at for p in batch[:pending])
            and all(at <= p[0] <= end for p in batch[pending:])
            and pending <= ready <= pending + attempt,
            "order batch",
        )
        previous = check
        if size == 98 and not pending:
            used.append(
                dict(
                    tick=tick,
                    attempt=attempt,
                    ready=ready,
                    cost_us=end - at,
                    command=batch[0][1] if ready else None,
                    check=check,
                )
            )
    return used


def defer(rows, index):
    """Keep sample/check times and all other packets. Delay just one delivery."""
    require(0 <= index < len(rows) - 1, "need a following tick")
    *times, batch = rows[index]
    *following, rest = rows[index + 1]
    require(len(batch) == 1, "ambiguous batch")
    at = times[-1] + 1
    require(
        at < following[0] and (not rest or at < rest[0][0]), "ambiguous next arrival"
    )
    altered = list(rows)
    altered[index] = (*times, [])
    altered[index + 1] = (*following, [(at, *batch[0][1:]), *rest])
    return altered


def review(exe, folder):
    v = {}
    r = last.review(exe, folder, inputs=v)
    first, rows, _ = last.replay.verified_batches(v)
    files = v["files"]
    order = v["data"].get("pick_order")
    events = path.ack.records(files["mcu.csv"], {"pick_order"})["pick_order"]
    used = updates(order, events, rows)
    for event in used:
        i = event["tick"] - 3000
        if event["ready"] and i < 63:
            event["deferred"] = last.replay.run_batches(exe, first, defer(rows, i))[:3]
    routes = route(files, v["writes"])
    _, _, _, _, frames, down = path.inspect_trace(v)
    r.update(
        order=order,
        eligible=used,
        commands=len(routes),
        max_route_ns=max(map(sum, routes.values())),
    )
    if r["reason"] == 6:
        cmd = r["command"]
        r["route_ns"] = routes[cmd]
        r["enter_us"] = frames[cmd].entered // 1000 - r["pick"]
        if v["data"]["case"] == "ackwrite":
            r["pause"] = path.ack_delay(files["router.log"], down.index(frames[cmd]))
    return r


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("folders", type=Path, nargs="+")
    with tempfile.TemporaryDirectory() as tmp:
        exe = Path(tmp) / "probe"
        last.replay.build(exe)
        for folder in p.parse_args().folders:
            print(json.dumps(review(exe, folder)), flush=True)
