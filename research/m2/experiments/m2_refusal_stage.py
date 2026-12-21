"""Offline DISARM candidate retaining the first final primary refusal."""

from pathlib import Path

import m2_disarm_timing as base
import m2_runtime_stamp as stamp
from m2_window_trace import replace


def stage(source, output):
    old, pin = base.stage(source, output)
    if (
        old != base.STAMP.decode()
        or pin != "8de1264759578afe48e3954f1b49497ee175d1e347cda1201fb5de0689180b14"
    ):
        raise ValueError("D1 changed")
    header = Path(__file__).with_suffix(".h")
    (output / header.name).write_bytes(header.read_bytes())
    ino = output / "sketch.ino"
    s = replace(ino.read_text(), old, stamp.ZERO)
    for a, b in (
        (
            "static m2timing::Log stageLog;",
            """static m2timing::Log stageLog;
#include "m2_refusal_stage.h"
static m2refusal::Log refusalLog;""",
        ),
        (
            "    if(i>=m2timing::Offset)",
            """    if(i>=m2refusal::Offset)return atomic_get(&m2boot::ready) ?
        refusalLog.read(i-m2refusal::Offset,m2boot::id,uint32_t(atomic_get(&incident.refused)),
                        linkProbe.m[m2link::LastSeq]) : 0;
    if(i>=m2timing::Offset)""",
        ),
        (
            "const bool timingActive=seq+1u-m2timing::First<m2timing::Count;",
            """const bool timingActive=seq+1u-m2timing::First<m2timing::Count ||
        (seq+1u>=m2refusal::Start && !refusalLog.stopped && !atomic_get(&linkFrozen));""",
        ),
        (
            "      if (linkProbe.sealed) atomic_set(&linkFrozen,1);",
            """      if(!refusalLog.stopped)
        refusalLog.push(s.seq,{offBegin,offSent,offEnd,querySent,readStart,sampleUs,
                               s.imuUs,lockAt,lockedAt,adoptedAt},uint32_t(atomic_get(&incident.refused)));
      if (linkProbe.sealed) atomic_set(&linkFrozen,1);""",
        ),
    ):
        s = replace(s, a, b)
    page = output / "m2_page_trace.h"
    page.write_text(
        replace(
            page.read_text(),
            "    } else if(start >= m2timing::Offset){",
            """    } else if(start >= m2refusal::Offset){
        return start==m2refusal::Offset && count==m2timing::Words &&
               readCapture(start)==m2refusal::Magic;
    } else if(start >= m2timing::Offset){""",
        )
    )
    ino.write_text(s)
    new = stamp.index(output)
    ino.write_text(replace(s, stamp.ZERO, new))
    return new, stamp.index(output)
