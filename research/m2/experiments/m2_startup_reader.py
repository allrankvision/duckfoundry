"""Read and verify M2Q1 startup observations without any build dependencies."""

import secrets

STAMP = b"4918676ef3a2c06f9d9a3f116f4b63bdf81913daa4eab0ce081e13764a089faf"


def decode(request, reply):
    return _decode(request, reply, STAMP)


def _decode(request, reply, stamp):
    if (
        type(request) is not bytes
        or len(request) != 20
        or request[:4] != b"M2Q1"
        or len(set(request[4:])) < 2
        or type(reply) is not bytes
        or len(reply) != 192
        or reply[:84] != request + stamp
        or len(set(reply[84:100])) < 2
        or reply[100:] != bytes(92)
    ):
        raise ValueError("invalid startup witness")
    return reply[84:100]


def read(bridge):
    """Single call on a supplied, already authorized channel. Retain both originals."""
    return _read(bridge, decode)


def _read(bridge, decoder):
    request = b"M2Q1" + secrets.token_bytes(16)
    reply = bridge.call("duck_m2_page", request, timeout=0.2)
    return decoder(request, reply), request, reply


def record(bridge, path):
    """Preserve the pre-binding bytes even if the trial never publishes a zip."""
    return _record(bridge, path, read)


def _record(bridge, path, reader):
    import os
    import tempfile
    from pathlib import Path

    dest = Path(path)
    if os.path.lexists(dest):
        raise FileExistsError(dest)
    startup, request, reply = reader(bridge)
    with tempfile.TemporaryDirectory(dir=dest.parent) as folder:
        tmp = Path(folder) / "preflight"
        with tmp.open("xb") as out:
            out.write(request + reply)
            out.flush()
            os.fsync(out.fileno())
        if tmp.read_bytes() != request + reply:
            raise ValueError("changed preflight")
        os.link(tmp, dest)
    return startup, request + reply


def identify(raw):
    if type(raw) is not bytes or len(raw) != 212:
        raise ValueError("missing original preflight")
    return decode(raw[:20], raw[20:])


def trial_tag(raw, nonce):
    """Bind both originals to a fresh per-capture nonce, even on the same boot."""
    import hashlib
    import uuid

    identify(raw)
    if type(nonce) is not bytes or len(nonce) != 16 or not any(nonce):
        raise ValueError("invalid capture nonce")
    return uuid.UUID(bytes=hashlib.sha256(b"M2Q1-trial" + raw + nonce).digest()[:16])
