"""Stage a separate offline DISARM variant with lock-scoped connection checks."""

from pathlib import Path

import m2_refusal_stage
import m2_restore_audit as audit
import m2_runtime_stamp as stamp
from m2_refusal_reader import STAMP
from m2_window_trace import LIB, replace


def extend(sketch):
    lib = sketch / LIB
    h = Path(__file__).with_suffix(".h")
    (lib / h.name).write_bytes(h.read_bytes())
    path = lib / "seriallink/link.h"
    text = path.read_text()
    key = "    void capture(m2window::Snapshot& out,"
    path.write_text(
        replace(
            text,
            key,
            """    uint32_t localNumber() const {return nonce;}
    uint32_t peerNumber() const {return peer.nonce;}
"""
            + key,
        )
    )
    path = lib / "seriallink_transport.h"
    key = "if (trace) m2capture::rates().observe(link.baudRate(), result != 4);"
    path.write_text(
        '#include "m2_link_observe.h"\n'
        + replace(
            path.read_text(),
            key,
            """if (trace) {
            m2capture::rates().observe(link.baudRate(), result != 4);
            m2identity::log().observe(session(),link.localNumber(),link.peerNumber());
        }""",
        )
    )


def stage(source, output):
    old, tree = m2_refusal_stage.stage(source, output)
    audit.require(old.encode() == STAMP and tree == audit.REFUSAL_TREE, "R1 changed")
    extend(output)
    ino = output / "sketch.ino"
    s = replace(ino.read_text(), old, stamp.ZERO)
    key = "    if(i>=m2refusal::Offset)"
    s = replace(
        s,
        key,
        """    static_assert(m2refusal::Offset+m2timing::Words==m2identity::Offset);
    if(i>=m2identity::Offset)return atomic_get(&m2boot::ready) ?
        m2identity::log().read(i-m2identity::Offset,m2boot::id) : 0;
"""
        + key,
    )
    page = output / "m2_page_trace.h"
    key = "    } else if(start >= m2refusal::Offset){"
    page.write_text(
        replace(
            page.read_text(),
            key,
            """    } else if(start >= m2identity::Offset){
        return start==m2identity::Offset && count==m2identity::Words &&
               readCapture(start)==m2identity::Magic;
"""
            + key,
        )
    )
    ino.write_text(s)
    new = stamp.index(output)
    ino.write_text(replace(s, stamp.ZERO, new))
    return new, stamp.index(output)
