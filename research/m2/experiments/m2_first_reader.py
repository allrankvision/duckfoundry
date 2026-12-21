"""Review the stopped J2 page against the verified J1 and first-refusal records."""
import hashlib
import uuid
import struct

if __package__:
    from . import m2_budget_reader as budget
else:
    import m2_budget_reader as budget

STAMP = b"7919b0c4cff2096bc44e36067312337c1bf40f624281d8fe0f9a1d5d7230b96f"
OFFSET, WORDS, MAGIC, DEPTH = 5436, 20, 0x4D324A32, 8
require = budget.require


def decode_startup(request, reply):
    return budget.rx.startup._decode(request, reply, STAMP)


def identify(raw):
    require(type(raw) is bytes and len(raw) == 212, "J2 startup")
    return decode_startup(raw[:20], raw[20:])


def record(bridge, path):
    startup = budget.rx.startup
    return startup._record(bridge, path, lambda b: startup._read(b, decode_startup))


def trial_tag(raw, nonce):
    identify(raw)
    require(type(nonce) is bytes and len(nonce) == 16 and any(nonce), "J2 nonce")
    return uuid.UUID(bytes=hashlib.sha256(b"M2Q1-trial" + raw + nonce).digest()[:16])


def unpack(words, boot, incident):
    w = budget.checked(words)
    require(len(w) == WORDS and type(boot) is bytes and len(set(boot)) > 1
            and struct.pack("<4I", *w[6:10]) == boot, "J2 identity")
    magic, seq, target, last, final, depth = w[:6]
    require(magic == MAGIC and depth == DEPTH and budget.FIRST <= last <= final
            and final == incident["final_tick"] and target == (incident["first_refusal"] or 0),
            "J2 generation")
    require((not target and last == final) or budget.FIRST <= target <= last, "J2 cutoff")
    if target and last - target < DEPTH:
        require(seq == target == w[10], "J2 wrong frame")
        return "retained", w[10:]
    require(not seq and not any(w[10:]), "J2 unrelated frame")
    return ("overwritten" if target else "no_refusal"), None


def joint(words, aggregate, boot, incident, timing, stages, refusal, transport):
    status, extra = unpack(words, boot, incident)
    result = budget.joint(aggregate, boot, incident, timing, stages, refusal, transport,
                          extra=extra)
    result["first_refusal"]["ring"] = status
    return result
