"""Guard a fresh, disposable M2I1 diagnostic sketch in place."""

from hashlib import sha256
from pathlib import Path


def stage(output):
    output = Path(output)
    bus, ino = output / "scs_bus.h", output / "sketch.ino"
    header = Path(__file__).with_suffix(".h")
    if any(p.is_symlink() or p.stat().st_nlink != 1 for p in (bus, ino)):
        raise ValueError("expected private sketch files")
    if sha256(bus.read_bytes()).hexdigest() != (
        "0ff2d7953d6a85939ab0900a3332369ad25836d91d239ba3f4397f68ea7e3ff5"
    ):
        raise ValueError("unexpected rt02 bus implementation")
    text = bus.read_text().replace(
        '#include "protocol.h"', '#include "protocol.h"\n#include "m2_disarm_bus.h"'
    )
    # Reject oversized/null payloads before the historical encoder copies them.
    text = text.replace(
        "  uint8_t wire[",
        """  if (nLen != 2 || !nDat) { m2bus::reject(); return; }
  uint8_t wire[""",
    )
    if text.count("Serial1.write(") != 2 or text.count("m2bus::reject()") != 1:
        raise ValueError("unexpected bus outlets")
    text = text.replace("Serial1.write(", "m2bus::send(Serial1, ")
    sketch = ino.read_text()
    for marker, addition in (
        ("static m2incident::Log incident;", ""),
        (
            "static uint32_t bindCapture(MsgPack::bin_t<uint8_t> bytes) {",
            "\n  if (m2bus::failed()) return 0;",
        ),
        (
            "static uint32_t readCapture(uint32_t i) {",
            "\n  if (m2bus::failed()) return 0;",
        ),
        ("bool localOk = ", "!m2bus::failed() && "),
    ):
        if sketch.count(marker) != 1:
            raise ValueError("missing or ambiguous " + marker)
        sketch = sketch.replace(marker, marker + addition)
    with (output / header.name).open("xb") as dest:
        dest.write(header.read_bytes())
    bus.write_text(text)
    ino.write_text(sketch)
