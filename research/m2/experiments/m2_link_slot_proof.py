"""Offline M2C1 causal check. Never infer a specific overwritten ID from batch size."""
import argparse
import csv
import hashlib
import io
import json
from pathlib import Path
import zipfile

import m2_consume_reader as consume
import m2_first_reader as first
import m2_incident_reader as incident
import m2_router_archive as router
from m2_slot_match import screen
import m2_stream_review as stream
import m2_window_reader as window

host, require = consume.host, consume.require
ROOT = Path(__file__).resolve().parents[1]


def assess(raw, words):
    consume.correlate(raw, words)
    return screen([r for r in host.decode(raw) if r.outcome == host.SENT],
                  consume.decode(words))


def ring_summary(rows):
    """Outside M2C1, report the existence of replacement without inventing an ID."""
    return dict(first=rows[0].seq, last=rows[-1].seq,
                events=[dict(tick=r.seq, prior=r.prior if r.flags & 1 else None,
                             selected=r.command, batch=r.batch,
                             skipped_one=bool(r.flags & 1 and
                                              (r.command - r.prior) & consume.MASK == 2),
                             overwritten_count=r.batch - 1,
                             overwritten_ids=None)
                        for r in rows if r.seq > 3063 and
                        incident.reason(r) & (incident.GAP | incident.REPLACED)])


def j2(folder):
    meta = json.loads((folder / "external.json").read_bytes())
    path = folder / "receipt.zip"
    blob = path.read_bytes()
    report = router.review(path, folder / "receipt.router", meta["tag"], meta["boot"],
                           startup=bytes.fromhex(meta["startup"]), before=meta["before"],
                           digest=meta["digest"], preflight=(folder / "preflight.bin").read_bytes())
    require(report["mcu_source"] == first.STAMP.decode(), "expected J2")
    side = (folder / "receipt.router").read_bytes()
    require(hashlib.sha256(side).hexdigest() == meta["digest"] and
            hashlib.sha256(blob).hexdigest() == json.loads(side)["capture_sha256"],
            "changed input")
    with zipfile.ZipFile(io.BytesIO(blob)) as z:
        receipt = json.loads(z.read("receipt.json"))
        rt, detail, words, marker, ring, _ = receipt["voltage"]["blocks"]
        result = assess(z.read("host.bin"), words)
        attempts = window.decode(detail, rt)["attempts"]
        rows = incident.decode(ring, marker, attempts, consume.decode(words))["rows"]
    return dict(archive_checked=True, hardware_clearance=False, early=result,
                incident=ring_summary(rows))


def simulation(folder):
    data = json.loads((folder / "read.json").read_bytes())
    require(data["router_pair"] and data["status"] == "complete"
            and data["trace_ok"] and data["pacer_exit"] == 0, "incomplete simulation")
    files = stream.capture_files(folder, data)
    router.pair.simulation(files, data)
    return assess(files["host.bin"], json.loads(files["blocks.json"])[2])


def batch():
    echo = ROOT / "runs/m2-goal-p0echo-20261221"
    fixtures = ROOT / "runs/m2-goal-p0j2refresh-20261221/test4"
    with (echo / "results.csv").open() as f:
        trials = {r["trial"]: int(r["overwritten"]) for r in csv.DictReader(f)}
    require(len(trials) == 24, "echo coverage")
    windows = {}
    for name, count in trials.items():
        folder = (ROOT / name).resolve()
        require(folder.is_relative_to(echo), "foreign archive")
        result = simulation(folder)
        require(result["status"] == "checked" and len(result["overwritten"]) == count,
                "different echo result")
        windows[name] = result
    rejected = {}
    for key in ("normal", "loss"):
        try:
            j2(fixtures / key)
        except ValueError as exc:
            require(str(exc) == "M2C1 source chronology", "unexpected rejection")
            rejected[key] = str(exc)
        else:
            raise ValueError("impossible legacy receipt accepted")
    return dict(hardware_clearance=False, echo=windows, rejected_legacy_j2=rejected)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--receipt", type=Path)
    args = parser.parse_args()
    print(json.dumps(j2(args.receipt) if args.receipt else batch(), indent=2))
