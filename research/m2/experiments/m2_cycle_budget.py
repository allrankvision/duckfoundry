"""Offline-only full-run timing page for the X1 DISARM source."""
from pathlib import Path

import m2_runtime_stamp as stamp
import m2_rx_cycle
from m2_window_trace import replace


def stage(source, output):
    old, tree = m2_rx_cycle.stage(source, output)
    if tree != "5163e0b1228ed1213c9820eaee3f1cf721384617432ff32a150a88f0965b888e":
        raise ValueError("unexpected X1 source")
    header = Path(__file__).with_suffix(".h")
    (output / header.name).write_bytes(header.read_bytes())
    ino = output / "sketch.ino"
    s = replace(ino.read_text(), old, stamp.ZERO)
    key = "static m2rx::Frozen<m2refusal::Depth> rxLog;"
    s = replace(s, key, key + """
#include "m2_cycle_budget.h"
static_assert(m2rx::Offset+m2rx::Words==m2budget::Offset);
static m2budget::Trace cycleBudget;""")
    key = "    if(i>=m2rx::Offset){"
    s = replace(s, key, """    if(i>=m2budget::Offset)return atomic_get(&m2boot::ready) ?
        cycleBudget.read(i-m2budget::Offset,m2boot::id,linkProbe.m[m2link::LastSeq]) : 0;
""" + key)
    key = "  m2cost::Row pendingCost{};"
    s = replace(s, key, key + """
  static_assert(TICK_US==m2budget::Period);
  m2budget::Row budget{};
  bool budgetFinal=false;""")
    key = "    m2cost::Row cost{};"
    s = replace(s, key, key + """
    bool budgetActive=false;
    uint32_t budgetCheck=0;""")
    key = "      const uint32_t adoptedAt=micros();"
    s = replace(s, key, key + """
      budgetActive=true;budgetCheck=adoptedAt;""")
    key = "    deadline += TICK_US;\n    if(cost.seq || pendingCost.seq){"
    s = replace(s, key, """    deadline += TICK_US;
    if(budget.seq){
      cycleBudget.record(budget,budgetFinal);
      budget.seq=0;
    }
    if(budgetActive){
      budget={s.seq,deadline,start,readStart,sampleUs,budgetCheck,start+s.workUs,micros(),0,0};
      budgetFinal=linkProbe.sealed;
    }
    if(cost.seq || pendingCost.seq){""")
    key = "    if (remaining > 0) k_sleep(K_USEC(remaining));\n  }\n}\n\n\nstruct StateDelivery"
    s = replace(s, key, """    if(budgetActive){budget.finish=now;budget.ready=pendingCost.ready;}
""" + key)
    page = output / "m2_page_trace.h"
    key = "    } else if(start >= m2rx::Offset){"
    page.write_text(replace(page.read_text(), key, """    } else if(start >= m2budget::Offset){
        return start==m2budget::Offset && count==m2budget::Words &&
               readCapture(start)==m2budget::Magic;
""" + key))
    ino.write_text(s)
    new = stamp.index(output)
    ino.write_text(replace(s, stamp.ZERO, new))
    return new, stamp.index(output)
