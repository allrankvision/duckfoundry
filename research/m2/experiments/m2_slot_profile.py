"""Source identity for the staged C3 build. The earlier J2 pages are unchanged."""
import hashlib
import uuid

if __package__:
    from . import m2_startup_reader as startup
    from .m2_slot_reader import COMPACT_STAMP as STAMP
else:
    import m2_startup_reader as startup
    from m2_slot_reader import COMPACT_STAMP as STAMP


def decode_startup(request, reply):
    return startup._decode(request, reply, STAMP)


def identify(raw):
    if type(raw) is not bytes or len(raw) != 212:
        raise ValueError("C3 startup")
    return decode_startup(raw[:20], raw[20:])


def record(bridge, path):
    return startup._record(bridge, path, lambda b: startup._read(b, decode_startup))


def trial_tag(raw, nonce):
    identify(raw)
    if type(nonce) is not bytes or len(nonce) != 16 or not any(nonce):
        raise ValueError("C3 nonce")
    return uuid.UUID(bytes=hashlib.sha256(b"M2Q1-trial" + raw + nonce).digest()[:16])
