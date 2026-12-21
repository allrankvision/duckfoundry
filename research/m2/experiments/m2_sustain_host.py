"""Audit the host, command selection and shadow records of a sustained trial."""

import argparse
import io
import json
import struct
from pathlib import Path

import m2_host_timing as host
import m2_shadow_review as shadow
import m2_source_age as age
import m2_stream_review as stream
import m2_sustain_review as board
from verify_m2_stream import check_peer

require = host.require


def queue_phases(queue, method, expected, returned, last, mcu):
    """A callback submitted after stop returned cannot publish a new state.

    Count these separately. Do not discard missing callbacks during capture,
    any in-flight submission, or a post-stop publication.
    """
    require(isinstance(queue, list) and len(queue) >= len(expected) > 0, "queue count")
    index = 0
    sample = None
    for line in io.BytesIO(mcu):
        if line.startswith(b"tick,"):
            fields = line.split(b",")
            sample = (int(fields[2]), int(fields[3]))
        elif line.startswith(b"try,") and sample and sample[0] >= 3000:
            fields = line.split(b",")
            if int(fields[3]) or int(fields[13]):
                continue
            require(
                index < len(queue) and int(fields[2]) == sample[0],
                "missing queue submission",
            )
            row = queue[index]
            require(
                isinstance(row, list)
                and len(row) == 6
                and row[0] == method
                and tuple(row[1:3]) == sample
                and row[5] is True,
                "queued source",
            )
            index += 1
    require(index == len(queue), "unmatched submission")
    require(
        [tuple(row[1:3]) for row in queue[: len(expected)]] == expected,
        "unpublished state inside queue",
    )
    pending = queue[len(expected) :]
    previous = returned
    for _, seq, _, submitted, started, _ in pending:
        require(
            seq > last
            and type(submitted) is int
            and type(started) is int
            and returned < submitted
            and previous <= submitted <= started,
            "unexplained callback after stop",
        )
        previous = started
    return queue[: len(expected)], pending


def check(folder):
    peer = board.check(folder)
    d = json.loads((folder / "read.json").read_bytes())
    files = stream.capture_files(folder, d)
    payload = files["host.bin"]
    require(payload.startswith(b"M2H2"), "missing terminal record")
    rows = host.decode(payload)
    stop = host.Stop(*host.FOOT.unpack_from(payload, -host.FOOT.size))
    clocks = d["clocks"]
    require(
        d["terminal"] == stop._asdict()
        and clocks["stop"] <= stop.requested <= stop.returned <= clocks["returned"]
        and stop.command == peer["stop_command"]
        and d["peer_stop"] == check_peer(folder / "mcu.csv", rows, stop)
        and d["rejected_after_stop"]
        == [r.ordinal for r in rows[stop.boundary :] if r.kind == host.TX],
        "stop mismatch",
    )
    if peer["read_complete"]:
        require(
            payload == (folder / "verified.bin").read_bytes(), "readout host changed"
        )
        blocks = json.loads((folder / "blocks.json").read_bytes())
        receipt = json.loads((folder / "joint.json").read_bytes())
        stream.check_capture(files["board.bin"], blocks, receipt, payload, d["rate"])
    expected = [
        (e.source, e.sample_us)
        for e in rows
        if e.outcome == host.PUBLISHED and e.source >= 3000
    ]
    queue = json.loads(files["queue.json"])
    if "packed_frames" in d:
        require(
            type(d["packed_frames"]) is int and len(queue) <= d["packed_frames"],
            "packed queue overflow",
        )
    active, tail = queue_phases(
        queue,
        d["method"],
        expected,
        clocks["returned"],
        peer["last_seq"],
        files["mcu.csv"],
    )
    log = stream.check_handlers(d, expected, rows, json.dumps(active), last=190000)
    log["callbacks_submitted_after_stop"] = [r[1] for r in tail]
    runtime = shadow.check(d, files, rows)
    decisions = age.decisions(rows, queue, files["mcu.csv"])
    require(
        sum(r["source"] < 183000 for r in decisions) == runtime["disarm_sent"],
        "send coverage",
    )
    return {
        "board": peer,
        "host": {
            **({"packed_frames": d["packed_frames"]} if "packed_frames" in d else {}),
            **log,
            **runtime,
            "stop_us": (stop.returned - stop.requested) / 1000,
            "rejected_after_stop": len(d["rejected_after_stop"]),
        },
        "observed_sources": age.summary(decisions),
        "eligible_for_acceptance": False,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    try:
        report = check(parser.parse_args().folder)
    except (
        OSError,
        ValueError,
        KeyError,
        IndexError,
        TypeError,
        struct.error,
        AssertionError,
    ) as exc:
        print(
            json.dumps(
                {
                    "consistent": False,
                    "error": str(exc),
                    "eligible_for_acceptance": False,
                }
            )
        )
        raise SystemExit(2)
    print(json.dumps(report, indent=2))
    raise SystemExit(int(bool(report["board"]["reasons"])))
