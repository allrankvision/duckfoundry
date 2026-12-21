"""Offline only. Join host source bounds to simulated takes and historical echoes.

The source that a new DISARM references and the previous source still in
force have distinct deadlines. Never infer a take from a successful send.
"""

import json
import tarfile
from collections import Counter
from hashlib import sha256
from itertools import pairwise

import m2_archive_clock as clock
import m2_echo_ceiling as age
import m2_historical_lineage as lineage
import m2_host_timing as host
import m2_tick_replay as tick
from m2_read_span import History

require = host.require
LIMIT = age.LIMIT
ROOT = lineage.ROOT
EARLY = ROOT / "m2-goal-p0early-20261220/events.jsonl"
ARCHIVE = {
    "sketch/sketch.ino": "54970bf5bde2a92f53b6b0a9c75361a6724b61eaee644ea9588c654b3d4c67e1",
    "sketch/measured_seat_session.h": "b24c01dc3a199eead456ca53d788047efbd29e00671240e254a1feb47d3faa78",
}
COCKPIT = {
    "18-link-charged": "8d19d10657298a6f63506dba3ec173502f9622b33ecd44ad8f66416572ea4e23",
    "19-p0-watch": "ce5f61695860ee6c13e4bd4586992a45c22f4c21ace907135194abb857c4bf6f",
}


def classify(lo, hi):
    require(
        type(lo) is int and lo >= 0 and (hi is None or type(hi) is int and hi >= lo),
        "inconsistent age",
    )
    if lo >= LIMIT:
        return "expired"
    return "fresh" if hi is not None and hi < LIMIT else "unknown"


class Window:
    """One boot only. No automatic re-use across wraps or connection changes."""

    def __init__(self):
        self.history = History()
        self.echo = age.Ceiling()

    def observe(self, sample, decoded, echo, submitted):
        latest = self.history.observe(sample, decoded)
        earliest = None
        if echo:
            earliest = self.echo.observe(sample, echo, submitted, decoded)
        else:
            require(self.echo.previous is None and submitted is None, "lost echo")
        return earliest, latest, sample, decoded


def bounds(anchor, instant, source):
    earliest, latest, sample, decoded = anchor
    require(instant >= decoded and 0 < source <= sample, "publication order")
    # Read history gives a ceiling on the host time of the sample. Outward
    # pad both host stamps, add 1 MCU us of quantization, and round down.
    lo = max(0, (instant - latest - 2 * clock.PAD_NS) // 1050 - 1)
    hi = age.age_us(instant, earliest)
    delta = sample - source
    lo += delta
    if hi is not None:
        hi += delta
    return {"low": lo, "high": hi, "state": classify(lo, hi)}


def pinned(batch):
    root = ROOT / ("m2-controller-202612" + batch) / "probe01"
    if batch in COCKPIT:
        with tarfile.open(root / "bench-files.tar.gz") as tar:
            for name, pin in (
                ARCHIVE | {"python/posture_cockpit.py": COCKPIT[batch]}
            ).items():
                require(
                    sha256(tar.extractfile(name).read()).hexdigest() == pin,
                    "changed timing code",
                )
    else:
        clock.audit(root, "rt01" if batch == "19-p0-rt" else "rt02")


def historical(batch):
    pinned(batch)
    rx, tx, w = lineage.read_window(batch)
    ledger = []
    link = lineage.analyze(rx, tx, w, ledger.append)
    require(
        w[11] == 0 and w[34] < LIMIT and not any(w[12:16]), "board incoming or health"
    )
    table = {t[0]: t for t in tx}
    frames = {r[0]: r for r in rx}
    window = Window()
    anchors = {}
    for r in rx:
        seq, sample, _, echo = r[:4]
        if not w[5] <= seq <= w[6]:
            continue
        t = table[echo]
        require(t[1] < seq and t[3] == 0 and t[5] <= r[16], "invalid echo")
        anchors[seq] = window.observe(sample, r[16], echo, t[5])

    counts = Counter()
    exceptions = []
    peak = None
    for cmd, src, stamp, start, end, status, taken in ledger:
        if src not in anchors:
            counts["outside"] += 1
            continue
        anchor = anchors[src]
        require(cmd > frames[src][3] and anchor[2] == stamp, "reused command")
        at = bounds(anchor, start, stamp)
        after = bounds(anchor, end, stamp)
        counts[status] += 1
        counts["start_" + at["state"]] += 1
        counts["end_" + after["state"]] += 1
        sample_age = None
        if status == "observed":
            sample_age = frames[taken][1] - stamp
            require(at["low"] <= sample_age <= w[34] < LIMIT, "impossible adoption")
            if peak is None or sample_age > peak["sample_age"]:
                peak = {
                    "cmd": cmd,
                    "source": src,
                    "first_echo": taken,
                    "sample_age": sample_age,
                    "start": at,
                }
        if (
            at["state"] != "fresh"
            or after["state"] != "fresh"
            or (batch == "19-p0-rt02" and cmd == 78274)
        ):
            exceptions.append(
                {
                    "cmd": cmd,
                    "source": src,
                    "status": status,
                    "take_tick": taken,
                    "at_sample": sample_age,
                    "start": at,
                    "end": after,
                }
            )
    successors = {
        before[0]: after
        for before, after in pairwise(row for row in ledger if row[5] != "skipped")
    }
    late = []
    for e in link["expired"]:
        old = table[e["old"]]
        accepted = successors[old[0]]
        follower = table[accepted[0]]
        require(
            accepted[5] == "observed"
            and accepted[6] >= e["tick"]
            and (follower[0] != e["next"]) == e["next_skipped"],
            "ambiguous successor",
        )
        a = anchors[follower[1]]
        require(follower[2] == a[2] and old[2] <= a[2], "old source order")
        late.append(
            {
                "tick": e["tick"],
                "old": old[0],
                "next": follower[0],
                "next_source": follower[1],
                "old_at_sample": e["prior_source_at_sample_us"],
                "replacement_visible": frames[e["tick"]][3] != old[0],
                "old_at_submit": bounds(a, follower[5], old[2]),
                "new_at_submit": bounds(a, follower[5], a[2]),
                "immediate_skipped": e["next_skipped"],
                "replacement_tick": accepted[6],
                "new_at_sample": frames[accepted[6]][1] - follower[2],
            }
        )
    return {
        "counts": dict(counts),
        "board_max_adopted": w[34],
        "board_max_prior": w[22],
        "peak_visible": peak,
        "exceptions": exceptions,
        "prior_expired": late,
    }


def first_expiry(batches):
    """Find the first old-source failure in the simulated protection replay.

    Compare the replacement with the last actual take on which the outgoing
    source was still in time at check. No prediction of unseen packets.
    """
    old = last = None
    for tick_id, (_, take, _, check, packets) in enumerate(batches, 3000):
        require(len(packets) <= 1, "overwrite not supported")
        if old and check - old[3] >= LIMIT:
            require(last is not None, "missing prior take")
            return tick_id, old, last
        if packets:
            old = packets[0]
            require(check - old[3] < LIMIT, "incoming expired first")
        last = take
    return None


def handoff(failure, events):
    if failure is None:
        return None
    tick_id, (_, cmd, _, stamp), last = failure
    later = next((e for e in events if e["command"] > cmd), None)
    result = {"tick": tick_id, "old": cmd}
    if later is None:
        return result
    require(
        later["command"] == cmd + 1 and later["tick"] >= tick_id, "wrong replacement"
    )
    age_at_last = last - stamp
    start = later["prior_at_start"]
    result.update(
        next=later["command"],
        replacement_tick=later["tick"],
        old_at_last_take=age_at_last,
        old_at_submit=start,
        old_at_rx=later["prior_at_rx"],
        new_at_submit=later["start"],
        new_at_rx=later["rx"],
        new_at_take=later["take"],
    )
    require(later["prior_at_rx"] >= age_at_last, "unexpected receive")
    if start["low"] > age_at_last:
        result["timing"] = "submit_after"
    elif start["high"] is not None and start["high"] < age_at_last:
        result["timing"] = "submit_before"
    else:
        result["timing"] = "unknown"
    return result


def simulated(path, original):
    verified = {}
    tick.stream.review(ROOT / path, inputs=verified)
    _, batches, joint = tick.verified_batches(verified)
    matched = {e["command"]: e for e in joint["matched"]}
    # Reconstruct the state.commandSeq emitted after the take. This uses
    # only the prefix ending at the frame, never later adoption information.
    prior = {}
    active = None
    frames = {}
    echo = 0
    for seq, (_, take, sample, _, packets) in enumerate(batches, 3000):
        if packets:
            echo = packets[-1][1]
            prior[echo] = active
            active = packets[-1][3]
        frames[seq] = (sample, echo)
    window = Window()
    latest = None
    sent = {}
    out = []
    reference = {e["command"]: e for e in original}
    for r in verified["rows"]:
        if r.outcome == host.PUBLISHED and r.source in frames:
            sample, echo = frames[r.source]
            require(sample == r.sample_us and (not echo or echo in sent), "future echo")
            latest = window.observe(sample, r.rx_ns, echo, sent.get(echo))
        if r.outcome != host.SENT:
            continue
        require(r.command not in sent, "duplicate command")
        sent[r.command] = r.begin
        if r.source not in frames:
            continue
        require(
            latest and latest[2:] == (r.sample_us, r.rx_ns), "wrong dispatch source"
        )
        info = matched[r.command]
        e = reference.pop(r.command)
        require(
            info["source"] == e["source"] == r.source
            and info["tick"] == e["tick"]
            and e["selected"]
            and info["adopt_age_us"] == e["at_adopt_us"]
            and info["mcu_rx_age_us"] == e["at_rx_us"]
            and info["mcu_rx_age_us"] + info["write_to_take_us"] == e["at_take_us"],
            "join failed",
        )
        at = bounds(latest, r.begin, r.sample_us)
        require(
            at["low"]
            <= e["at_rx_us"]
            <= e["at_take_us"]
            <= e["at_adopt_us"]
            <= e["at_check_us"],
            "age order",
        )
        previous = prior[r.command]
        old_start = bounds(latest, r.begin, previous)
        old_rx = r.sample_us + e["at_rx_us"] - previous
        require(old_start["low"] <= old_rx, "invalid previous source age")
        out.append(
            {
                "trial": path,
                "prior_at_start": old_start,
                "prior_at_rx": old_rx,
                "command": r.command,
                "source": r.source,
                "echo": frames[r.source][1],
                "tick": info["tick"],
                "start": at,
                "rx": e["at_rx_us"],
                "take": e["at_take_us"],
                "adopt": e["at_adopt_us"],
                "check": e["at_check_us"],
            }
        )
    require(not reference, "missing command")
    return out, handoff(first_expiry(batches), out)


def simulate():
    raw = EARLY.read_bytes()
    require(
        sha256(raw).hexdigest()
        == "4f434101e17b41e58bc69ab192bd29eec5a230be83e1ea3896d87b92a634c886",
        "changed trial list",
    )
    trials = dict(map(json.loads, raw.splitlines()))
    require(len(trials) == 104, "incomplete trials")
    events, first = [], {}
    for path, prior in trials.items():
        rows, failure = simulated(path, prior)
        if failure:
            first[path] = failure
        events.extend(rows)
    require(
        all(
            e["trial"] in first and first[e["trial"]]["tick"] < e["tick"]
            for e in events
            if e["take"] >= LIMIT
        ),
        "late incoming before first trip",
    )
    require(len(events) == 3117, "coverage")
    return {
        "n": len(events),
        "first_expiry": first,
        "by_start": {
            state: {
                "n": len(rows),
                "late_rx": sum(r["rx"] >= LIMIT for r in rows),
                "late_take": sum(r["take"] >= LIMIT for r in rows),
                "late_adopt": sum(r["adopt"] >= LIMIT for r in rows),
            }
            for state in ("fresh", "unknown", "expired")
            for rows in [[r for r in events if r["start"]["state"] == state]]
        },
        "exceptions": [e for e in events if e["take"] >= LIMIT],
    }


if __name__ == "__main__":
    print(
        json.dumps(
            {
                "simulated": simulate(),
                "archives": {name: historical(name) for name in lineage.PINS},
                "hardware_clearance": False,
            },
            indent=2,
        )
    )
