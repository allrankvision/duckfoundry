"""Offline M2G2 variant of the boot-bound DISARM diagnostic."""

import argparse
from pathlib import Path

import m2_retry_board as gates
import m2_runtime_stamp as stamp
from m2_window_trace import LIB, replace


def extend(sketch):
    """Keep the M2W1 layout. Extend only the temporary snapshot and M2G2."""
    lib = sketch / LIB

    def patch(path, *pairs):
        s = path.read_text()
        for old, new in pairs:
            s = replace(s, old, new)
        path.write_text(s)

    patch(
        lib / "m2_window_trace.h",
        (
            "Stored { uint32_t ackUs; };",
            "Stored { uint32_t ackUs,localId,peerId,allocated,next; };",
        ),
    )
    patch(
        lib / "seriallink/link.h",
        ("uint32_t lastAckUs=0;", "uint32_t lastAckUs=0,allocated=0;"),
        (
            "out.ackUs = lastAckUs;",
            """out.ackUs = lastAckUs;
        out.localId=nonce;
        out.peerId=peer.nonce;
        out.allocated=allocated;
        out.next=nextSeq;""",
        ),
    )
    patch(
        lib / "seriallink/link.cpp",
        ("lastAckUs = 0;", "lastAckUs = 0;\n    allocated = 0;"),
        ("        nextSeq++;", "        nextSeq++;\n        ++allocated;"),
    )
    patch(
        sketch / gates.HEADER.name,
        ("0x4d324731, Header=8, Width=7", "0x4d324732, Header=8, Width=11"),
        ("postUs, flags;", "postUs, flags, localId, peerId, allocated, next;"),
        (
            "uint32_t since,uint32_t ackUs)",
            "uint32_t since,const m2window::Snapshot& snapshot)",
        ),
        (
            "since,ackUs,0,0,0};",
            """since,snapshot.ackUs,0,0,0,
           snapshot.localId,snapshot.peerId,snapshot.allocated,snapshot.next};""",
        ),
    )


def send(s):
    return replace(s, "reason,since,window.ackUs)", "reason,since,window)")


def stage(source, output):
    old, _ = gates.stage(source, output)
    extend(output)
    ino = output / "sketch.ino"
    s = send(replace(ino.read_text(), old, stamp.ZERO))
    ino.write_text(s)
    new = stamp.index(output)
    ino.write_text(replace(s, stamp.ZERO, new))
    return new, stamp.index(output)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("source", type=Path)
    cli.add_argument("output", type=Path)
    args = cli.parse_args()
    print(*stage(args.source, args.output))
