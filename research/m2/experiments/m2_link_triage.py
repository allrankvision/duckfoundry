"""Offline DISARM diagnostics. No device endpoint or deployment decision."""

import argparse
import json
from collections import Counter
from pathlib import Path

import m2_first_reader
import m2_historical_lineage as history
import m2_router_archive
from m2_last_pick import interval, require


def capacity(state, peer):
    """Freeze allocation and advertised credit. Which cumulative ACK would suffice?"""
    if state is None:
        return {"space": "unknown"}
    q, sent, credit, window, size, payload, ack = (
        state[k] for k in ("queued", "sent", "credit", "window", "size",
                           "payload", "acknowledged")
    )
    slots = min(credit, window)
    need = (size + payload - 1) // payload
    deficit = max(0, q + need - slots)
    result = dict(writable=state["writable"], required_segments=need,
                  queued_unsent=q - sent, in_flight=sent, acknowledged=ack)
    if not deficit:
        return dict(result, space="fits")
    if need > window:
        return dict(result, space="exceeds_window")
    if need > credit:
        return dict(result, space="needs_credit_change")
    target = ack + deficit
    if deficit > sent:
        return dict(result, space="needs_more_sent", target=target)
    # Even an ACK for the oldest segment may be insufficient. Router writes
    # prove neither delivery to the MCU nor their order vs the MCU lock.
    acks = peer.get("sent_span", {}).get("acks", [])
    evidence = next((a for a in acks if a["first_observed"] <= target <= a["through"]), None)
    return dict(result, space="awaiting_ack", target=target, router_ack=evidence)


def receipt(folder):
    meta = json.loads((folder / "external.json").read_bytes())
    report = m2_router_archive.review(
        folder / "receipt.zip", folder / "receipt.router", meta["tag"], meta["boot"],
        startup=bytes.fromhex(meta["startup"]), before=meta["before"],
        digest=meta["digest"], preflight=(folder / "preflight.bin").read_bytes(),
    )
    require(report["mcu_source"] == m2_first_reader.STAMP.decode(), "expected J2")
    peers = {(p["seq"], p["attempt"]): p for p in report["router_waiting"]}
    attempts = []
    for row in report["segments"]:
        seq, index = row["seq"], row["index"]
        attempts.append(dict(seq=seq, attempt=index, channel=row["channel"],
                             outcome=row["outcome"], reason=row["reason"],
                             **capacity(row["snapshot"], {} if row["channel"] else peers.get((seq, index), {}))))
    return dict(hardware_clearance=False, first=report["budget"]["first_refusal"],
                attempts=attempts)


def position(bounds, pick):
    lo, hi = bounds
    start, end = pick
    require(lo <= hi and start <= end, "reversed bounds")
    return "before" if hi < start else "after" if lo > end else "unknown"


def historical(name, ppm):
    """Screen the tick BEFORE an old source reaches 60 ms at sample time."""
    rx, tx, words = history.read_window(name)
    report = history.analyze(rx, tx, words)
    by = {t[0]: t for t in tx}
    counts = Counter()
    cases = []
    for i, x in enumerate(rx[:-1]):
        y = rx[i + 1]
        if not words[5] <= y[0] <= words[6] or y[0] != x[0] + 1:
            continue
        age = (y[1] - by[x[3]][2]) % 2**32
        require(age < 2**31, "source order")
        if age < 60000 or x[3] >= words[7]:
            continue
        # All MCU coordinates relative to sample x. For every visible echo,
        # host begin <= board take <= sample <= host callback entry.
        lower, upper = [], []
        for r in rx[max(0, i - 20):i + 21]:
            if words[5] <= r[0] <= words[6] and r[3] in by:
                delta = (r[1] - x[1] + 2**31) % 2**32 - 2**31
                lower.append((r[16], delta))
                upper.append((by[r[3]][5], delta))
        nxt = by[x[3] + 1]
        require(0 < x[6] < 75000, "work")
        pick = (-x[6], 0)
        begin, end = (interval(t, lower, upper, ppm) for t in nxt[5:7])
        start_side, end_side = position(begin, pick), position(end, pick)
        bucket = "75+" if age >= 75000 else "60-75"
        counts[(bucket, start_side, end_side)] += 1
        cases.append(dict(tick=x[0], prior_age_next_sample_us=age, command=nxt[0],
                          pick=pick, begin=begin, end=end,
                          begin_side=start_side, end_side=end_side))
    return dict(run=name, ppm=ppm, hardware_clearance=False,
                missing=report["missing"], counts={" ".join(k): v for k, v in sorted(counts.items())},
                cases=cases)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--receipt", type=Path)
    parser.add_argument("--ppm", type=int, default=10000)
    args = parser.parse_args()
    data = receipt(args.receipt) if args.receipt else [
        historical(name, args.ppm) for name in history.PINS
    ]
    print(json.dumps(data, indent=2))
