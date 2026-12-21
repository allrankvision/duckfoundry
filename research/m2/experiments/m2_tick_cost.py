"""Offline optional timing observer on top of the staged DISARM voltage probe."""

import argparse
from pathlib import Path

if __package__:
    from . import m2_voltage_trace as voltage
else:
    import m2_voltage_trace as voltage

replace = voltage.replace


def stage(source, output):
    voltage.stage(source, output)
    header = Path(__file__).with_suffix(".h")
    (output / header.name).write_bytes(header.read_bytes())
    ino = output / "sketch.ino"
    s = replace(
        ino.read_text(),
        "static m2voltage::Trace voltageTrace;",
        """static m2voltage::Trace voltageTrace;
#include "m2_tick_cost.h"
static_assert(m2voltage::First==m2cost::First && m2voltage::Length==m2cost::Count);
static_assert(m2voltage::Offset+m2voltage::Words==m2cost::Offset);
static m2cost::Trace costTrace;""",
    )
    s = replace(
        s,
        "    if(i>=m2voltage::Offset)",
        """    if(i>=m2cost::Offset)return costTrace.read(i-m2cost::Offset);
    if(i>=m2voltage::Offset)""",
    )
    s = replace(
        s,
        "    if (s.seq >= 3000u && !atomic_get(&linkFrozen)) {",
        """    m2cost::Row cost{};
    if (s.seq >= 3000u && !atomic_get(&linkFrozen)) {""",
    )
    s = replace(
        s,
        "        voltageTrace.record(",
        """        cost.seq=s.seq;
        cost.start=start;
        cost.begin=micros();
        voltageTrace.record(""",
    )
    s = replace(
        s,
        "servoReplyDetail.invalidPositionMask));\n      }",
        """servoReplyDetail.invalidPositionMask));
        cost.end=micros();
      }""",
    )
    s = replace(
        s,
        "      linkProbe.sample({s.seq,adoptedAt,",
        """      if(cost.seq){
        cost.check=adoptedAt;
        cost.seen=linkProbe.seen;
        cost.source=cost.seen ? priorSource : 0;
      }
      linkProbe.sample({s.seq,adoptedAt,""",
    )
    # Drain the previous row *before* sampling the scheduler clock. Keep the
    # current row local through the original overrun and sleep decisions.
    s = replace(
        s,
        "  uint32_t deadline = micros(), previous = deadline, seq = 0, lastCommandUs = 0;",
        """  static_assert(TICK_US==m2cost::Period);
  m2cost::Row pendingCost{};
  uint32_t deadline = micros(), previous = deadline, seq = 0, lastCommandUs = 0;""",
    )
    s = replace(
        s,
        "    k_sem_give(&reportReady);\n    deadline += TICK_US;\n    const uint32_t now = micros();",
        """    k_sem_give(&reportReady);
    deadline += TICK_US;
    if(cost.seq || pendingCost.seq){
      cost.stats=micros();
      if(pendingCost.seq) costTrace.record(pendingCost);
      pendingCost=cost;
      pendingCost.deadline=deadline;
    }
    const uint32_t now = pendingCost.finish = micros();""",
    )
    s = replace(
        s,
        "    const int32_t remaining = (int32_t)(deadline-micros());",
        "    const int32_t remaining = (int32_t)(deadline-(pendingCost.ready=micros()));",
    )
    ino.write_text(s)
    page = output / "m2_page_trace.h"
    page.write_text(
        replace(
            page.read_text(),
            "    } else if(start >= m2voltage::Offset){",
            """    } else if(start >= m2cost::Offset){
        if(readCapture(m2cost::Offset)!=m2cost::Magic)return false;
        end=m2cost::Offset+m2cost::Words;
    } else if(start >= m2voltage::Offset){""",
        )
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    stage(args.source, args.output)
