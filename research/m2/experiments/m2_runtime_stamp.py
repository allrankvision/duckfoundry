"""Stage the DISARM sketch with a source fingerprint in the binding reply.
The fingerprint covers the source tree with its own field zeroed. It identifies
a build input, not an attestation of executable bytes or a device credential.
"""

import argparse
import hashlib
import json
from pathlib import Path

import m2_tick_cost as cost

ZERO = "0" * 64


def index(root):
    entries = {
        "sketch/" + p.relative_to(root).as_posix(): hashlib.sha256(
            p.read_bytes()
        ).hexdigest()
        for p in root.rglob("*")
        if p.is_file()
    }
    return hashlib.sha256(
        json.dumps(entries, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()


def stage(source, output):
    cost.stage(source, output)
    ino = output / "sketch.ino"
    s = ino.read_text()
    start = s.index("static uint32_t bindCapture(")
    end = s.index("static uint32_t readCapture(", start)
    body = s[start:end].replace(
        "static uint32_t bindCapture(", "static uint32_t bindOnce("
    )
    body = cost.replace(
        body, "MsgPack::bin_t<uint8_t> bytes", "const MsgPack::bin_t<uint8_t>& bytes"
    )
    body += """
// Return bytes only after the one-shot binding succeeded. No new route,
// extra poll, or digest computation in the control loop.
static std::array<uint8_t,84> bindCapture(MsgPack::bin_t<uint8_t> bytes) {
  static constexpr char sourceId[] = "STAMP";
  static_assert(sizeof(sourceId)==65);
  std::array<uint8_t,84> reply{};
  if (bindOnce(bytes)!=m2capture::Magic) return reply;
  memcpy(reply.data(),"M2I1",4);
  memcpy(reply.data()+4,bytes.data(),16);
  memcpy(reply.data()+20,sourceId,64);
  return reply;
}
""".replace("STAMP", ZERO)
    ino.write_text(s[:start] + body + s[end:])
    stamp = index(output)
    ino.write_text(cost.replace(ino.read_text(), ZERO, stamp))
    return stamp, index(output)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    print(*stage(args.source, args.output))
