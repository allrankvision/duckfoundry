"""Deterministic, offline loss and delay injection across rt02 and an exit-policy shadow.

The MCU and host clocks have a stipulated mapping, no network or actuators.
Use only a hash-pinned archive and the reviewed portable policy. Main exports
the per-tick records and the raw M2H1/M2C1 data into a new directory.
"""

import argparse
import csv
import hashlib
import json
import tempfile
from pathlib import Path
from typing import NamedTuple

import m2_consume_reader as mcu
import m2_host_timing as host
import verify_m2_host as linux
import verify_m2_joint as joint

POLICY = "b5a07e2f0aca835112b92038e4a656dcb717db1af52a5f9752e71146e44901a9"
START = 1_000_000
PERIOD = 10_000
FIRST = 3000
N = 64


class Case(NamedTuple):
    kind: str
    begin: int = 10
    width: int = 0
    check_us: int = 50
    commit_us: int = 100

    @property
    def missing(self):
        if self.kind == "lost_rx":
            return range(self.begin, self.begin + self.width)
        if self.kind == "quiet_pause":
            return range(self.begin + 1, self.begin + 9)
        return range(0)


def generate():
    for offset, cost in [(50, 100), (4999, 0), (4999, 1), (5000, 0), (5001, 0)]:
        for start in (10, 11):
            for count in range(11):
                yield Case("lost_rx", start, count, offset, cost)
    for kind in ("lost_tx", "stall_rx", "stall_tx"):
        for width in range(1, 11):
            # lost_tx counts commands at 50 Hz. Stalls use 10 ms units.
            yield Case(kind, 10, width)
    for usec in [74999, 75000, 75001]:
        yield Case("host_pause", 10, usec)
        yield Case("quiet_pause", 10, usec)


def receive_stream(case):
    # 62 inputs leave two ticks of headroom for the final deferred dispatch.
    prev = 0
    for i in range(N - 2):
        if i in case.missing:
            continue
        sample = START + i * PERIOD
        at = sample + 4500
        if case.kind == "stall_rx" and i == case.begin:
            at += case.width * PERIOD
        # Ordered delivery after a hold. Never move a packet into the past.
        at = max(at, prev + 1000)
        prev = at
        yield i, sample, at


def schedule(case, traced):
    f = linux.Fixture(joint.ARCHIVE.parent, "rt02", traced, capacity=256)
    deferred = None

    def wake(ns):
        wait = f.dispatch(ns, 300_000)
        return ns + wait if wait else None

    for i, sample, at in receive_stream(case):
        ns = at * 1000
        # Each receive wakes the independent clock, unless its task is already
        # waiting on a gate. On equality make the new publication visible first.
        if deferred is not None and deferred < ns:
            deferred = wake(deferred)
            assert deferred is None
        f.receive(FIRST + i, sample, ns, 200_000)
        if case.kind in ("host_pause", "quiet_pause") and i == case.begin:
            assert deferred is None
            deferred = ns + case.width * 1000
        # If a timeout occurs during publication it must wait for the lock.
        if deferred is None or deferred <= f.lock.free:
            deferred = wake(deferred if deferred is not None else f.lock.free)
    if deferred is not None:
        assert wake(deferred) is None
    stats = f.result()
    stats["gaps"] = f.c.feedback_gaps
    return stats, f.trace if traced else None


def downlink(case, rows):
    sent = [r for r in rows if r.outcome == host.SENT]
    callbacks = []
    for r in sent:
        i = r.source - FIRST
        if case.kind == "lost_tx" and case.begin <= i < case.begin + 2 * case.width:
            continue
        at = (r.end + 999) // 1000 + 1000
        if case.kind == "stall_tx" and i == case.begin:
            at += case.width * PERIOD
        if callbacks:
            at = max(at, callbacks[-1][2] + 1000)
        callbacks.append((r.command, r.sample_us, at))
    assert callbacks and callbacks[-1][-1] <= START + (N - 1) * PERIOD - 3500
    return callbacks


def build(path, folder):
    policy = path.read_bytes()
    if hashlib.sha256(policy).hexdigest() != POLICY:
        raise ValueError("expected reviewed m2_exit_policy.h")
    code = (
        policy.decode().removeprefix("#pragma once")
        + "\n"
        + Path(__file__).with_name("m2_loss_replay.cpp").read_text()
    )
    staged = folder / "sketch"
    joint.native.trace.stage(joint.ARCHIVE, staged)
    joint.build(joint.ARCHIVE, False, folder / "base", code)
    joint.build(staged, True, folder / "logged", code)


def verify(case, folder, dest):
    dest.mkdir()
    baseline, _ = schedule(case, False)
    stats, trace = schedule(case, True)
    assert baseline == stats
    receipt = trace.export(dest / "host.bin")
    data = (dest / "host.bin").read_bytes()
    rows = host.decode(data)
    callbacks = downlink(case, rows)
    lost = len(case.missing)
    payload = f"{case.check_us} {case.commit_us} {case.missing.start} {lost} {len(callbacks)}\n"
    payload += "".join(f"{n} {s} {t}\n" for n, s, t in callbacks)
    (dest / "input.txt").write_text(payload)
    raw = joint.run(folder / "logged", payload)
    words = raw.pop()
    assert raw == joint.run(folder / "base", payload)
    assert len(raw) == N * 2 + 4
    take_data = raw[: 2 * N : 2]
    decisions = raw[1 : 2 * N : 2]
    probe, unapproved, stand, timed = raw[-4:]
    link = mcu.correlate(data, words)
    assert not link["eligible_for_acceptance"]
    decoded = mcu.decode(words)
    assert [(w.seq, w.source_us, w.rx_us) for w in decoded["writes"]] == callbacks
    assert len(link["unclassified"]) == (case.width if case.kind == "lost_tx" else 0)
    assert sum(g["missing"] for g in stats["gaps"]) == lost
    assert probe[3] == N and probe[36] == lost and not probe[15]
    if case.kind == "quiet_pause":
        pulse = [
            r for r in rows if r.kind == host.TX and r.source == FIRST + case.begin
        ]
        assert len(pulse) == 1 and pulse[0].point - pulse[0].rx_ns == case.width * 1000
        assert pulse[0].outcome == (host.SENT if case.width < 75000 else host.REJECTED)
    for j, (take, d) in enumerate(zip(take_data, decisions, strict=True)):
        seq, at, number, source, faults, *policy = d
        assert seq == FIRST + j == take[0]
        assert at == START + PERIOD * j + case.check_us
        assert number == (take[3] if take[2] else 0)
        assert number == decoded["takes"][j].accepted
        assert not number or source == next(s for n, s, _ in callbacks if n == number)
        if j:
            assert (faults & decisions[j - 1][4]) == decisions[j - 1][4]
        for i, summary in enumerate((unapproved, stand, timed)):
            if summary[0] and at + case.commit_us >= summary[0]:
                assert policy[i] != 0
    assert decisions[-1][4] == probe[8]
    assert not unapproved[0] or unapproved[6] == 5
    result = {
        "case": case._asdict(),
        "receipt": receipt,
        "stats": stats,
        "supervisor": probe,
        "ticks": decisions,
        "take_data": take_data,
        "default": unapproved,
        "commissioned": stand,
        "timer": timed,
        "words": words,
        "join": link,
    }
    (dest / "result.json").write_text(json.dumps(result, separators=(",", ":")) + "\n")
    first = next((r for r in decisions if r[4]), None)
    assert (not first and not probe[26]) or (
        first and first[4] == probe[26] and first[0] == probe[28]
    )
    return dict(
        **case._asdict(),
        sent=len(stats["sent"]),
        skipped=stats["skipped"],
        host_age_ns=stats["age"],
        gaps=lost,
        unmatched=len(link["unclassified"]),
        overwritten=len(decoded["overwritten"]),
        bits=probe[8],
        max_old_us=probe[22],
        old_expired=probe[10],
        bad_incoming=probe[11],
        first_bits=probe[26],
        first_tick=probe[28],
        prior=probe[29],
        old_age_us=probe[31],
        next=probe[32],
        new_age_us=probe[33],
        default_hard=unapproved[2],
        pol_at=stand[0],
        pol_reason=stand[1],
        pol_action=stand[6],
        pol_age=stand[5],
        timer_at=timed[0],
        timer_age=timed[5],
        later=stand[7],
    )


def check(policy, dest):
    if not __debug__:
        raise RuntimeError("assertions required")
    dest.mkdir(parents=True, exist_ok=False)
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        build(policy, folder)
        results = [
            verify(c, folder, dest / f"{i:03d}") for i, c in enumerate(generate())
        ]
    with (dest / "summary.csv").open("x", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=results[0], lineterminator="\n")
        writer.writeheader()
        writer.writerows(results)
    return results


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("policy", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    print(len(check(args.policy, args.output)), "offline cases verified")
