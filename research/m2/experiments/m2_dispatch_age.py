"""Causal pre-dispatch screen vs. archived DISARM receiver checkpoints.

No device or policy interaction. Assume a continuous clock pair over the
trial, with at most (1+ppm/1e6) host us per MCU us. No shared time origin.
"""

import json
from collections import deque

if __package__:
    from . import m2_consume_reader as consume
    from . import m2_source_age as source
else:
    import m2_consume_reader as consume
    import m2_source_age as source
host, require = source.host, source.require


def predict(rows, ppm):
    """Only previously published samples and the current decision are visible."""
    require(type(ppm) is int and 0 <= ppm <= 100000, "rate allowance")
    rate = 1000000 + ppm
    history = deque()
    previous = None
    elapsed = 0
    for r in rows:
        if r.outcome == host.PUBLISHED:
            if previous is not None:
                delta = consume.elapsed(previous.sample_us, r.sample_us)
                require(delta > 0, "duplicate sample")
                elapsed += delta
            previous = r
            while history and elapsed - history[0][0] > 500000:
                history.popleft()
            history.append((elapsed, r))
        if r.outcome != host.SENT:
            continue
        require(
            previous is not None
            and (r.source, r.sample_us, r.rx_ns)
            == (previous.source, previous.sample_us, previous.rx_ns),
            "wrong publication",
        )
        # From sample i to decision >= callback i to decision. Convert the
        # latter to MCU us, subtract sample i..j and allow 1 us quantization
        # plus 2 us per host stamp. A small lower bound proves nothing.
        floor, anchor = max(
            (((r.point - a.rx_ns - 4000) * 1000) // rate - (elapsed - t) - 1, a.source)
            for t, a in history
        )
        yield (
            r.command,
            {"floor_us": max(0, floor), "anchor": anchor, "source": r.source},
        )


def replay(folder, ppm=10000):
    verified = {}
    source.stream.review(folder, inputs=verified)
    rows = verified["rows"]
    files = verified["files"]
    events = source.decisions(rows, json.loads(files["queue.json"]), files["mcu.csv"])
    require(verified["data"].get("queue_trace") is True, "missing submission trace")
    # Use only feedback for which the replay verified handler coverage.
    predictions = dict(predict((r for r in rows if 3000 <= r.source <= 3063), ppm))
    joint = verified["joint"]
    by_cmd = {r["command"]: r for r in joint["matched"]}
    require(len(by_cmd) == len(joint["matched"]), "command reuse")
    for e in events:
        cmd = e["command"]
        r = by_cmd.pop(cmd, None)
        require(
            r
            and cmd in predictions
            and r["source"] == e["source"] == predictions[cmd]["source"]
            and r["mcu_rx_age_us"] == e["at_rx_us"]
            and r["overwritten"] != e["selected"],
            "receiver mismatch",
        )
        e.update(predictions[cmd], at_take_us=None, at_adopt_us=r["adopt_age_us"])
        if e["selected"]:
            e["at_take_us"] = e["at_rx_us"] + r["write_to_take_us"]
            require(
                r["tick"] == e["tick"]
                and e["at_take_us"] <= e["at_adopt_us"] <= e["at_check_us"],
                "selection order",
            )
    return events
