"""Check a stopped, simulated M2X1 trial and its nested notification stamps.

No controller imports or device access. Original external identity/digest must
be saved independently. Identifies accidental mixing, not device attestation.
"""

import hashlib
import io
import json
import zipfile
from contextlib import contextmanager
from unittest.mock import patch

import m2_host_timing as host
import m2_router_archive as archive
import m2_rx_reader as rx
from m2_host_timing import require
from m2_readout import binding_bytes
from m2_stock_compact import ROW, Journal, correlate


class Observer:
    """Only for the memory-only owner fixture. One controller and one trial."""

    def __init__(self, *, inline=False):
        self.inline = inline
        self.tag = None
        self.log = Journal(8192)

    def bind(self, tag, reply, preflight):
        require(self.tag is None and not self.log.count, "already bound")
        self.startup = rx.identify(preflight)
        require(
            reply == binding_bytes(tag, startup=self.startup, with_stages="rx"),
            "incorrect binding",
        )
        self.tag = tag

    @contextmanager
    def instrument(self, lib):
        require(not self.inline, "double instrumentation")
        cls = lib.posture.PostureController
        original = cls._send_motion_locked

        def send(c, fb, mode, target):
            require(self.tag and c.lock._is_owned() and mode == 0, "unbound send")
            bridge = c.bridge
            notify = bridge.notify
            seen = False

            def stamp(name, packet):
                nonlocal seen
                require(not seen and name == "duck_command", "duplicate notify")
                seen = True
                begin = self.log.ns()
                try:
                    value = notify(name, packet)
                except BaseException:
                    self.log.append(c.seq, fb, start, begin, self.log.ns(), False)
                    raise
                self.log.append(c.seq, fb, start, begin, self.log.ns(), True)
                return value

            with patch.object(bridge, "notify", stamp):
                start = self.log.ns()
                result = original(c, fb, mode, target)
            require(seen, "no notify")
            return result

        with patch.object(cls, "_send_motion_locked", send):
            yield

    def freeze(self):
        require(self.tag and self.log.records(), "empty observation")
        return (
            (b"M2N2" if self.inline else b"M2N1")
            + self.tag
            + self.startup
            + bytes(self.log.data[: self.log.count * ROW.size])
        )


def review(folder, external, preflight, compact):
    """Require complete nested evidence. Never infer missing notify timings."""
    tag, boot = external["tag"], external["boot"]
    startup = bytes.fromhex(external["startup"])
    require(
        type(compact) is bytes
        and compact[:4] == (b"M2N2" if external.get("inline", False) else b"M2N1")
        and compact[4:36] == bytes.fromhex(tag) + startup
        and 0 < len(compact) - 36 <= 8192 * ROW.size
        and (len(compact) - 36) % ROW.size == 0
        and hashlib.sha256(compact).hexdigest() == external["compact_sha256"],
        "different compact journal",
    )
    path = folder / "receipt.zip"
    side = folder / "receipt.router"
    data = side.read_bytes()
    blob = path.read_bytes()
    require(
        hashlib.sha256(data).hexdigest() == external["digest"]
        and hashlib.sha256(blob).hexdigest() == json.loads(data)["capture_sha256"],
        "different stopped files",
    )
    archive.review(
        path,
        side,
        tag,
        boot,
        startup=startup,
        before=external["before"],
        digest=external["digest"],
        preflight=preflight,
    )
    with zipfile.ZipFile(io.BytesIO(blob)) as z:
        sent = [e for e in host.decode(z.read("host.bin")) if e.outcome == host.SENT]
        _, _, words, marker, _, _ = json.loads(z.read("receipt.json"))["voltage"][
            "blocks"
        ]
    rows = list(ROW.iter_unpack(compact[36:]))
    require(len(sent) == len(rows), "incomplete notify journal")
    for e, (cmd, source, sample, start, begin, end, ok) in zip(sent, rows, strict=True):
        require(
            (cmd, source, sample) == (e.command, e.source, e.sample_us)
            and ok == 1
            and e.begin <= start <= begin <= end <= e.end,
            "different dispatch",
        )
    report = correlate(rows, words, session=marker[5])
    if compact[:4] == b"M2N1":
        # Old wrapper includes admission. Never label that interval encoding.
        for r in report["matched"]:
            r["pre_notify_ns"] = r.pop("encode_ns")
    return report
