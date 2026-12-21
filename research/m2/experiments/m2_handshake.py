"""Read only the local seriallink fixture's complete handshake prefix.

The nonce pair is a correlation aid, not a unique device or boot identity.
Reject resets and even same-number restarts after the first DATA or ACK.
"""

import csv

if __package__:
    from .m2_host_timing import require
else:
    from m2_host_timing import require

MCU, ROUTER = "to_go", "to_cpp"  # senders, indexed by destination


def pair(trace, rate):
    rows = csv.reader(trace.splitlines())
    params = {}
    echoed = set()
    traffic = set()
    for row in rows:
        if not row:
            continue
        require(row[0] != "hello", "orphan handshake")
        if row[0] != "wire":
            continue
        require(len(row) == 11 and row[1] in (MCU, ROUTER), "wire header")
        direction = row[1]
        kind = int(row[6])
        if kind in (1, 2):
            require(len(echoed) == 2, "incomplete handshake")
            traffic.add(direction)
            continue
        require(kind in (4, 5) and not traffic, "reset or new session")
        fields = next(rows, None)
        require(
            fields and len(fields) == 8 and fields[:3] == ["hello", direction, row[6]],
            "missing handshake",
        )
        nonce, echo, payload, window, mask = map(int, fields[3:])
        require(
            0 <= nonce < 2**32
            and payload == 256
            and window == (4 if direction == MCU else 8)
            and 0 < mask < 2**14
            and int(row[10]) == (13 if kind == 5 else 9)
            and row[7:10] == ["0"] * 3,
            "handshake shape",
        )
        identity = nonce, mask
        require(
            params.setdefault(direction, identity) == identity, "changed parameters"
        )
        if kind == 5:
            peer = MCU if direction == ROUTER else ROUTER
            require(peer in params and params[peer][0] == echo, "wrong echo")
            echoed.add(direction)
        else:
            require(not echo and direction not in echoed, "late SYN")
    require(len(traffic) == 2, "incomplete duplex session")
    shared = params[MCU][1] & params[ROUTER][1]
    require(
        rate in (1000000, 2000000)
        and shared.bit_length() == (7 if rate == 1000000 else 10),
        "handshake rate",
    )
    return params[MCU][0], params[ROUTER][0]


def compare(trace, router, rate):
    ids = pair(trace, rate)
    lines = [r for r in csv.reader(router.splitlines()) if r and r[0] == "linkids"]
    require(
        len(lines) == 1 and tuple(map(int, lines[0][1:])) == ids, "Router link mismatch"
    )
    return ids
