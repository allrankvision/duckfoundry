"""Persist optional Router evidence separately from an already stopped capture.

Never opens a connection. The caller owns the authorized stats channel and
keeps the original identities, before-sample and returned digest independently.
Digests detect accidental edits, not a malicious replacement of all inputs.
"""

import hashlib
import json
import os
import tempfile
from pathlib import Path

if __package__:
    from . import m2_router_timing as timing
else:
    import m2_router_timing as timing

pair = timing.pair
require = pair.require
LIMIT = 128 * 1024


def _encode(data):
    return json.dumps(
        data, sort_keys=True, separators=(",", ":"), allow_nan=False
    ).encode()


def _digest(blob):
    return hashlib.sha256(blob).hexdigest()


def _check(blob, tag, boot, startup, before, preflight):
    (_, _, rate, ids), _ = pair.snapshot(before)
    return pair.frozen(blob, tag, boot, startup, rate, ids, preflight=preflight)


def review(path, sidecar, tag, boot, *, startup, before, digest, preflight=None):
    """Offline only. Recompute the request and diagnosis from the two files."""
    with Path(sidecar).open("rb") as f:
        raw = f.read(LIMIT + 1)
    require(len(raw) <= LIMIT and _digest(raw) == digest, "changed Router archive")
    data = json.loads(raw)
    require(
        type(data) is dict
        and set(data) == {"capture_sha256", "before", "after", "m2_ack_v2"}
        and _encode(data) == raw
        and _encode(data["before"]) == _encode(before),
        "different Router inputs",
    )
    blob = Path(path).read_bytes()
    require(_digest(blob) == data["capture_sha256"], "changed stopped capture")
    report = _check(blob, tag, boot, startup, before, preflight)
    after = data["after"]
    trace = data["m2_ack_v2"]
    require(
        type(after) is dict
        and "m2_ack_v2" not in after
        and type(trace) is str
        and len(trace) <= 2 * 64 * 481,
        "invalid history fields",
    )
    after["m2_ack_v2"] = bytes.fromhex(trace)
    require(after["m2_ack_v2"].hex() == trace, "noncanonical trace")
    return timing.attach(report, before, after)


def collect(bridge, path, sidecar, tag, boot, *, startup, before, preflight=None):
    """One query after stop. Publish only after a complete offline re-read."""
    dest = Path(sidecar)
    if os.path.lexists(dest):
        raise FileExistsError(dest)
    blob = Path(path).read_bytes()
    first = json.loads(_encode(before))
    if preflight is not None:
        timing.check_preflight(first)
    report = _check(blob, tag, boot, startup, first, preflight)
    with tempfile.TemporaryDirectory(dir=dest.parent) as folder:
        tmp = Path(folder) / "history"
        after = timing.read_history(bridge, first, report["segments"]).copy()
        trace = after.pop("m2_ack_v2")
        data = _encode(
            {
                "capture_sha256": _digest(blob),
                "before": first,
                "after": after,
                "m2_ack_v2": trace.hex(),
            }
        )
        require(len(data) <= LIMIT, "oversized Router archive")
        with tmp.open("xb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        digest = _digest(data)
        review(
            path,
            tmp,
            tag,
            boot,
            startup=startup,
            before=before,
            digest=digest,
            preflight=preflight,
        )
        os.link(tmp, dest)
        return digest
