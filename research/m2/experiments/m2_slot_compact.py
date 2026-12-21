"""Offline build only. Retain M2C2 unmodified and add its frozen compact view."""
from pathlib import Path

import m2_runtime_stamp as stamp
import m2_slot_window
from m2_window_trace import replace


def stage(source, output):
    old, tree = m2_slot_window.stage(source, output)
    if tree != "fd710f884c5bd459a8544b650c1a5b6ee7d6315c33807d841e00fb6ff59fb4a3":
        raise ValueError("unexpected M2C2 source")
    header = Path(__file__).with_suffix(".h")
    (output / header.name).write_bytes(header.read_bytes())
    ino = output / "sketch.ino"
    s = replace(ino.read_text(), old, stamp.ZERO)
    key = "static m2slot::Trace slotWindow;"
    s = replace(s, key, key+'\n#include "m2_slot_compact.h"')
    key = "    if(i>=m2slot::Offset)return"
    s = replace(s, key, """    if(i>=m2compact::Offset)return atomic_get(&m2boot::ready) ?
        m2compact::read(slotWindow,i-m2compact::Offset,m2boot::id,linkProbe.m[m2link::LastSeq]) : 0;
""" + key)
    page = output / "m2_page_trace.h"
    key = "    } else if(start >= m2slot::Offset){"
    page.write_text(replace(page.read_text(), key, """    } else if(start >= m2compact::Offset){
        constexpr auto base=m2compact::Offset;
        if(readCapture(base)!=m2compact::Magic)return false;
        const auto rows=readCapture(base+3);
        if(rows>m2slot::Capacity)return false;
        end=base+m2slot::Header+m2compact::Width*rows;
""" + key))
    ino.write_text(s)
    new = stamp.index(output)
    ino.write_text(replace(s, stamp.ZERO, new))
    return new, stamp.index(output)
