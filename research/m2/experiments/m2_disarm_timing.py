"""Offline extension of frozen M2G2, with a distinct source identity."""

from pathlib import Path

import m2_runtime_stamp as stamp
import m2_segment_board as base
from m2_stage_reader import MAGIC, OFFSET, STAMP, decode, decode_words, read_frozen
from m2_window_reader import require
from m2_window_trace import replace

__all__ = ["MAGIC", "OFFSET", "STAMP", "decode", "decode_words", "read_frozen", "stage"]


def stage(source, output):
    old, pin = base.stage(source, output)
    require(
        pin == "a3f430eb29c1fa990db9886e6749dce1897aa01aa3328c51454353537aa606ed",
        "G2 changed",
    )
    header = Path(__file__).with_suffix(".h")
    (output / header.name).write_bytes(header.read_bytes())
    ino = output / "sketch.ino"
    s = replace(ino.read_text(), old, stamp.ZERO)
    for a, b in (
        (
            "static m2gates::Log gateLog;",
            """static m2gates::Log gateLog;
#include "m2_disarm_timing.h"
static_assert(m2gates::Offset+m2gates::Header+m2gates::Width*m2gates::Capacity==m2timing::Offset);
static m2timing::Log stageLog;""",
        ),
        (
            "    if(i>=m2gates::Offset)",
            """    if(i>=m2timing::Offset)return atomic_get(&m2boot::ready) ? stageLog.read(i-m2timing::Offset,m2boot::id) : 0;
    if(i>=m2gates::Offset)""",
        ),
        (
            "    setTorqueEnable(false);\n    const uint32_t offEnd=micros();",
            """    const bool timingActive=seq+1u-m2timing::First<m2timing::Count;
    scsWriteByte(0xFE, ADDR_TORQUE, 0);
    const uint32_t offSent=timingActive?micros():0;
    Serial1.flush();
    const uint32_t offEnd=micros();""",
        ),
        (
            "    readAllState(); Serial1.flush();",
            """    readAllState();
    const uint32_t querySent=timingActive?micros():0;
    Serial1.flush();""",
        ),
        (
            "    voltage.seq = s.seq; voltage.sampleUs = sampleUs;\n    k_mutex_lock(&motorsMu, K_FOREVER);",
            """    voltage.seq = s.seq; voltage.sampleUs = sampleUs;
    const uint32_t lockAt=timingActive?micros():0;
    k_mutex_lock(&motorsMu, K_FOREVER);
    const uint32_t lockedAt=timingActive?micros():0;""",
        ),
        (
            "      if (linkProbe.sealed) atomic_set(&linkFrozen,1);",
            """      if(cost.seq){
        const uint32_t beforeLog=micros();
        stageLog.record(s.seq,{offBegin,offSent,offEnd,querySent,readStart,sampleUs,
                              s.imuUs,lockAt,lockedAt,adoptedAt});
        stageLog.cost(s.seq,micros()-beforeLog);
      }
      if (linkProbe.sealed) atomic_set(&linkFrozen,1);""",
        ),
    ):
        s = replace(s, a, b)
    page = output / "m2_page_trace.h"
    page.write_text(
        replace(
            page.read_text(),
            "    } else if(start >= m2gates::Offset){",
            """    } else if(start >= m2timing::Offset){
        return start==m2timing::Offset && count==m2timing::Words &&
               readCapture(start)==m2timing::Magic;
    } else if(start >= m2gates::Offset){""",
        )
    )
    ino.write_text(s)
    new = stamp.index(output)
    ino.write_text(replace(s, stamp.ZERO, new))
    return new, stamp.index(output)
