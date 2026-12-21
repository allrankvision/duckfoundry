"""Offline M2Z2 variant. A fresh MCU startup sample accompanies both replies."""

import argparse
from pathlib import Path

import m2_runtime_stamp as stamp
import m2_terminal_trace as terminal
from m2_tick_cost import replace


def stage(source, output):
    old, _ = terminal.stage(source, output)
    header = Path(__file__).with_suffix(".h")
    (output / header.name).write_bytes(header.read_bytes())
    ino = output / "sketch.ino"
    s = replace(ino.read_text(), old, stamp.ZERO)
    for before, after in (
        (
            "static std::array<uint8_t,84> bindCapture",
            '#include "m2_terminal_boot.h"\nstatic std::array<uint8_t,100> bindCapture',
        ),
        (
            "std::array<uint8_t,84> reply{};",
            "std::array<uint8_t,100> reply{};\n  if(!atomic_get(&m2boot::ready))return reply;",
        ),
        ('"M2I1",4', '"M2I2",4'),
        (
            "memcpy(reply.data()+20,sourceId,64);",
            "memcpy(reply.data()+20,sourceId,64);\n  memcpy(reply.data()+84,m2boot::id,16);",
        ),
        (
            'k_thread_name_set(&reportThread, "duck_report100");',
            'k_thread_name_set(&reportThread, "duck_report100");\n  m2boot::start();',
        ),
    ):
        s = replace(s, before, after)
    ino.write_text(s)
    trace = output / "m2_terminal_trace.h"
    data = replace(
        trace.read_text(),
        "0x4d325a31, Offset=4186, Words=12",
        "0x4d325a32, Offset=4186, Words=16",
    )
    data = replace(
        data,
        "if (!flags || link!=session",
        "if (!atomic_get(&m2boot::ready) || !flags || link!=session",
    )
    trace.write_text(
        replace(data, "out[11]=0;", "out[11]=0;\n        memcpy(out+12,m2boot::id,16);")
    )
    new = stamp.index(output)
    ino.write_text(replace(s, stamp.ZERO, new))
    return new, stamp.index(output)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("source", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    print(*stage(args.source, args.output))
