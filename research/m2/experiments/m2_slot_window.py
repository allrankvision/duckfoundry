"""Stage an isolated DISARM sketch with a late command-window observer."""
from pathlib import Path

import m2_first_budget
import m2_runtime_stamp as stamp
from m2_window_trace import replace


def stage(source, output):
    old, tree = m2_first_budget.stage(source, output)
    if tree != "259839e019453471add94da53ff3c04388a1732f71e5bfb39c3226fc989cfe1f":
        raise ValueError("unexpected J2 source")
    header = Path(__file__).with_suffix(".h")
    (output / header.name).write_bytes(header.read_bytes())
    ino = output / "sketch.ino"
    s = replace(ino.read_text(), old, stamp.ZERO)
    key = "static m2first::Trace firstBudget;"
    s = replace(s, key, key + """
#include "m2_slot_window.h"
static_assert(m2first::Offset+m2first::Words==m2slot::Offset);
static m2slot::Trace slotWindow;""")
    key = "    if(i>=m2first::Offset)return"
    s = replace(s, key, """    if(i>=m2slot::Offset)return atomic_get(&m2boot::ready) ?
        slotWindow.read(i-m2slot::Offset,m2boot::id,linkProbe.m[m2link::LastSeq]) : 0;
""" + key)
    key = "  if (origin != Bridge.getLinkTransport()->session()) {"
    s = replace(s, key, key + """
    slotWindow.reject(true);""")
    key = "  else ++invalidCommands;"
    s = replace(s, key, key + """
  if(valid)slotWindow.write(cmd.seq,cmd.sourceUs,entryUs,latestCommandRxUs,
                            origin,uint32_t(atomic_get(&bridgeReconnects)));
  else slotWindow.reject(false);""")
    key = "    const uint32_t pickedUs=micros();"
    s = replace(s, key, key + """
    slotWindow.pick(seq+1u,start,pickedUs,receivedBatch,got,got?cmd.seq:0u,
                    got?cmd.sourceUs:0u,uint32_t(atomic_get(&registeredSession)),
                    uint32_t(atomic_get(&bridgeReconnects)),atomic_get(&linkFrozen));""")
    page = output / "m2_page_trace.h"
    key = "    } else if(start >= m2first::Offset){"
    page.write_text(replace(page.read_text(), key, """    } else if(start >= m2slot::Offset){
        constexpr auto base=m2slot::Offset;
        if(readCapture(base)!=m2slot::Magic)return false;
        const auto rows=readCapture(base+3);
        if(rows>m2slot::Capacity)return false;
        end=base+m2slot::Header+m2slot::Width*rows;
""" + key))
    ino.write_text(s)
    new = stamp.index(output)
    ino.write_text(replace(s, stamp.ZERO, new))
    return new, stamp.index(output)
