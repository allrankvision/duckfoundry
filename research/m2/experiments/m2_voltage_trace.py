"""Stage a disposable offline rt02 DISARM variant, no new routes or periodic traffic."""

import argparse
from pathlib import Path

if __package__:
    from . import m2_incident_trace as incident
else:
    import m2_incident_trace as incident

replace = incident.replace


def stage(source, output):
    incident.stage(source, output)
    for name in ("m2_voltage_window.h", "m2_voltage_span.h", "m2_voltage_trace.h"):
        with (output / name).open("xb") as dest:
            dest.write(Path(__file__).with_name(name).read_bytes())
    ino = output / "sketch.ino"
    text = replace(
        ino.read_text(),
        "static m2incident::Log incident;",
        """static m2incident::Log incident;
#include "m2_voltage_trace.h"
static_assert(m2incident::Offset+m2incident::Header+m2incident::Capacity*m2incident::Width==m2voltage::Offset);
static m2voltage::Trace voltageTrace;""",
    )
    text = replace(
        text,
        "    return incident.read(",
        """    if(i>=m2voltage::Offset)return voltageTrace.read(i-m2voltage::Offset);
    return incident.read(""",
    )
    text = replace(
        text,
        "      bool localOk = !m2bus::failed()",
        """      if(s.seq-m2voltage::First<m2voltage::Length){
        voltageTrace.record(s.seq,m2voltage::inspect(replyWindow,servoRxMask,pairValid,
            survey.liveVoltage,servoReplyDetail.badChecksumMask,servoReplyDetail.invalidPositionMask));
      }
      bool localOk = !m2bus::failed()""",
    )
    ino.write_text(text)
    page = output / "m2_page_trace.h"
    page.write_text(
        replace(
            page.read_text(),
            "    } else if (start >= m2incident::Offset) {",
            """    } else if(start >= m2voltage::Offset){
        if(readCapture(m2voltage::Offset)!=m2voltage::Magic)return false;
        end=m2voltage::Offset+m2voltage::Words;
    } else if (start >= m2incident::Offset) {""",
        )
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    stage(args.source, args.output)
