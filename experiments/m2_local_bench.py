"""Build the checked motion table and runtime without importing capture or simulation tools."""

import json
from hashlib import sha256

from build_m2_local import BASE, FW, ROOT, array, digest, replace

UNIT = 360.0 / 4095
BANK = ROOT / "runs/m2-dec14-live/multi02/transfer05/shadow/bank.json"
BANK_SHA = "af40af1c74ae35218372982c7d520d886e0c80f65dca1fc5481b4182b74733fa"
HOLD, LOWER, SIT = 457, 1557, 1857  # indices relative to the common tail
# Fixed corrections to the shared transfer05 skill in signed bus ticks.
# The first unloads the trunk, the second folds each knee near the seated stop.
TRANSFER = (0, -18, -50, -32, 18, 0, 18, 50, 32, -18)
LANDING = (0, -12, 50, 80, 30, 0, 12, -50, -80, -30)


def corrected_tail(tail, *, return_to_transfer=False):
    for i, row in enumerate(tail):
        if i < 90:
            offset, u = TRANSFER, 1 - i / 90
        elif i > SIT - 150:
            offset = TRANSFER if return_to_transfer else LANDING
            u = min(1.0, (i - SIT + 150) / 150)
        else:
            yield tuple(row)
            continue
        w = u * u * (3 - 2 * u)
        changed = tuple(
            x + round(w * z) for x, z in zip(row, (*offset, 0, 0, 0, 0), strict=True)
        )
        if any(not -2048 <= x <= 2047 for x in changed):
            raise ValueError("invalid corrected motion")
        yield changed


class Skill:
    def __init__(self, chains, shift, tail, *, return_to_transfer=False):
        if (
            len(chains) != 2
            or len(shift) != 14
            or any(not abs(v) <= 2 for v in shift)
            or len(tail) != 2007
            or any(
                len(row) != 14
                or any(type(v) is not int or not -2048 <= v <= 2047 for v in row)
                for row in tail
            )
            or tail[HOLD] != tail[LOWER]
        ):
            raise ValueError("invalid shared motion")
        self.chains = chains
        self.bias = tuple(v / UNIT for v in shift)
        self.tail = tuple(corrected_tail(tail, return_to_transfer=return_to_transfer))


def load_skill(chains, *, return_to_transfer=False):
    data = BANK.read_bytes()
    if sha256(data).hexdigest() != BANK_SHA:
        raise ValueError("unexpected motion bank")
    b = json.loads(data)
    if b["chains"] != chains:
        raise ValueError("sole calibration mismatch")
    return Skill(chains, b["shift"], b["tail"], return_to_transfer=return_to_transfer)


def skill_header(folder):
    from posture_head_geometry import HEAD_CHAIN, HEAD_UP

    binding = json.loads((folder / "binding.json").read_bytes())
    if (
        digest(BASE / "host/posture_head_geometry.py")
        != binding["files"]["python/posture_head_geometry.py"]
    ):
        raise ValueError("head chain")
    skill = load_skill(binding["chains"], return_to_transfer=True)
    return (
        "constexpr V headUp="
        + array(HEAD_UP)
        + ";\n"
        + "constexpr Link neck[4]="
        + array([(i, [0, 0, 0], a) for i, a in reversed(HEAD_CHAIN)])
        + ";\n"
        + "constexpr double bias[14]={"
        + ",".join(map(repr, skill.bias))
        + "};\n"
        + "constexpr int16_t motion[2007][14]={\n"
        + ",\n".join(map(array, skill.tail))
        + "};\n"
    )


def live_session(folder, dest):
    """Compile a real-input session with no source of motion or gain requests."""
    header = dest / "sketch/measured_seat_session.h"
    s = header.read_text()
    code = ""
    previous = "entry"
    for name in ("cycle", "session", "supervisor", "gains", "runtime"):
        code += replace(
            (FW / f"m2_local_{name}.h").read_text(),
            f'#include "m2_local_{previous}.h"',
            "",
        )
        previous = name
    code = replace(code, '#include "m2_local_skill.h"', skill_header(folder))
    s = replace(
        s,
        "static m2local::Entry localEntry;",
        code
        + """
static m2local::Runtime localRuntime;
static const auto& localEntry=localRuntime.guard().session.entry;""",
    )
    s = replace(
        s,
        "  localEntry.sample(f);",
        """  localRuntime.sample(f,micros(),false,f.healthy,nullptr);""",
    )
    s = replace(
        s,
        "  State decision=localEntry.finish(now);",
        """  uint16_t raw[15]{};
  Transaction tx{};
  Action a=localRuntime.consume(now,false,tx,raw);
  State decision=(a==Action::Off && tx.op==Op::None)?localEntry.result:Stopped;
  now=micros();""",
    )
    s = replace(s, "0x4d320001", "0x4d320003")
    header.write_text(s)
