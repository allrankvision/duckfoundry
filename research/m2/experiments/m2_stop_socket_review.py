"""Read only the local stop contention fixture. All intervals use host monotonic ns."""

import argparse
import csv
import json
import sys
from pathlib import Path
from types import SimpleNamespace as NS

from m2_host_timing import require
from m2_socket_trace import decode
from pip._vendor import msgpack


def measure(record):
    candidate, site, ms = (record[k] for k in ("candidate", "site", "ms"))
    require(
        type(candidate) is bool
        and site in ("entry", "write", "partial")
        and type(ms) is int
        and ms in (0, 36, 80),
        "case",
    )
    m = record["marks"]
    require(all(type(t) is int and t > 0 for t in m.values()), "clock")
    require(
        m["pause"]
        <= m["request"]
        <= m["signal"]
        <= m["hold"]
        <= m["resume"]
        <= m["acquired"]
        <= m["returned"]
        and m["signal"] <= m["attempt"] <= m["acquired"]
        and m["resume"] - m["hold"] >= ms * 1000000,
        "lock order",
    )
    cancelled = candidate and site == "entry"
    terminal = 1 if cancelled else 2
    require(
        record["seq"] == terminal and len(record["peer"]) == terminal, "command count"
    )
    sent = (
        []
        if cancelled
        else [NS(command=1, sample_us=30000000, begin=0, end=m["acquired"])]
    )
    stop = NS(command=terminal, begin=m["acquired"], end=m["returned"])
    writes = record["writes"]
    commands = decode(json.dumps(writes), sent, stop)
    buf = b"".join(bytes.fromhex(w[3]) for w in writes)
    previous = 0
    for cmd, (stamp, frame) in enumerate(record["peer"], 1):
        require(
            type(stamp) is int and stamp >= max(previous, commands[cmd][1]),
            "peer clock",
        )
        packet = msgpack.packb(
            [2, "duck_command", [bytes.fromhex(frame)]], use_bin_type=True
        )
        require(buf.startswith(packet), "different peer bytes")
        buf = buf[len(packet) :]
        previous = stamp
    require(not buf, "additional writes")
    if site == "partial":
        require(
            writes[0][1] <= m["pause"]
            and len(bytes.fromhex(writes[0][3])) == 8
            and writes[1][0] >= m["resume"]
            and writes[1][2] == writes[0][2] - 8,
            "split",
        )
    else:
        require(writes[0][0] >= m["resume"], "premature write")
    if candidate and not cancelled:
        require(commands[1][3] <= m["attempt"], "terminal before drain")
    _, first, _, end = commands[terminal]
    return {
        "candidate": candidate,
        "site": site,
        "ms": ms,
        "ordinary": terminal - 1,
        "hold_ns": m["resume"] - m["hold"],
        "before_lock_ns": m["attempt"] - m["request"],
        "lock_ns": m["acquired"] - m["attempt"],
        "prepare_ns": first - m["acquired"],
        "write_ns": end - first,
        "return_ns": m["returned"] - m["request"],
        "peer_ns": previous - m["request"],
        "after_resume_ns": previous - m["resume"],
        "peer_after_return": previous > m["returned"],
        "hardware_clearance": False,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("logs", type=Path, nargs="+")
    results = [
        measure(json.loads(line))
        for path in parser.parse_args().logs
        for line in path.read_text().splitlines()
    ]
    writer = csv.DictWriter(sys.stdout, fieldnames=list(results[0]))
    writer.writeheader()
    writer.writerows(results)
