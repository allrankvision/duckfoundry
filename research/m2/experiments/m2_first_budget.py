"""Stage a separate J2 DISARM source locally, without a transport or deploy path."""
from pathlib import Path

import m2_cycle_budget
import m2_runtime_stamp as stamp
from m2_window_trace import replace


def stage(source, output):
    old, tree = m2_cycle_budget.stage(source, output)
    if tree != "7929988319194e864e0049f9233ac82e109c5213abe08379ff3ee1b3ba59c9c0":
        raise ValueError("unexpected J1 source")
    header = Path(__file__).with_suffix(".h")
    (output / header.name).write_bytes(header.read_bytes())
    ino = output / "sketch.ino"
    s = replace(ino.read_text(), old, stamp.ZERO)
    key = "static m2budget::Trace cycleBudget;"
    s = replace(s, key, key + """
#include "m2_first_budget.h"
static m2first::Trace firstBudget;""")
    key = "    if(i>=m2budget::Offset)return"
    s = replace(s, key, """    if(i>=m2first::Offset)return atomic_get(&m2boot::ready) ?
        firstBudget.read(i-m2first::Offset,m2boot::id,uint32_t(atomic_get(&incident.refused)),
                         linkProbe.m[m2link::LastSeq],cycleBudget) : 0;
""" + key)
    key = "      cycleBudget.record(budget,budgetFinal);"
    s = replace(s, key, """      firstBudget.push(budget,uint32_t(atomic_get(&incident.refused)));
""" + key)
    page = output / "m2_page_trace.h"
    key = "    } else if(start >= m2budget::Offset){"
    page.write_text(replace(page.read_text(), key, """    } else if(start >= m2first::Offset){
        return start==m2first::Offset && count==m2first::Words &&
               readCapture(start)==m2first::Magic;
""" + key))
    ino.write_text(s)
    new = stamp.index(output)
    ino.write_text(replace(s, stamp.ZERO, new))
    return new, stamp.index(output)
