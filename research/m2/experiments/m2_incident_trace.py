"""Stage the optional rolling M2I1 observer on a disposable rt02 DISARM sketch."""

import argparse
from pathlib import Path

if __package__:
    from . import m2_disarm_bus
    from . import m2_route_trace as routes
else:
    import m2_disarm_bus
    import m2_route_trace as routes

replace = routes.replace


def stage(source, output):
    routes.stage(source, output)
    header = Path(__file__).with_suffix(".h")
    (output / header.name).write_bytes(header.read_bytes())
    ino = output / "sketch.ino"
    s = replace(
        ino.read_text(),
        "static m2capture::Capture capture;",
        """static m2capture::Capture capture;
#include "m2_incident_trace.h"
static_assert(m2capture::Offset + m2capture::Width == m2incident::Offset, "M2I1 offset");
static_assert(m2link::limit == 75000u, "check changed");
static m2incident::Log incident;""",
    )
    s = replace(
        s,
        "  return capture.read(i-m2capture::Offset,",
        """  if (i >= m2incident::Offset) {
    if (capture.read(0,atomic_get(&registeredSession),atomic_get(&bridgeReconnects),
                     m2capture::rates()) != m2capture::Magic) return 0;
    return incident.read(i-m2incident::Offset,linkProbe.m[m2link::LastSeq]);
  }
  return capture.read(i-m2capture::Offset,""",
    )
    # Timestamp selection while commandMu still protects the selected packet.
    # Reuse the exact M2C1 stamp when the short initial capture is active.
    s = replace(
        s,
        """    if (takeRow) {
      takeRow->takeUs=micros();""",
        """    const uint32_t pickedUs=micros();
    if (takeRow) {
      takeRow->takeUs=pickedUs;""",
    )
    s = replace(
        s,
        "    setTorqueEnable(false);\n    drainServoRx();\n    beginStateRead();",
        """    const uint32_t offBegin=micros();
    setTorqueEnable(false);
    const uint32_t offEnd=micros();
    drainServoRx();
    beginStateRead();""",
    )
    s = replace(
        s,
        "      linkProbe.sample({s.seq,adoptedAt,",
        """      const uint32_t prior=linkProbe.command, priorSource=linkProbe.source;
      const uint32_t priorCheck=linkProbe.adopted;
      const uint32_t incidentFlags=(linkProbe.seen ? 1u:0u) |
                                   (got ? 2u:0u) | (continuous ? 4u:0u);
      linkProbe.sample({s.seq,adoptedAt,""",
    )
    s = replace(
        s,
        "      if (linkProbe.sealed) atomic_set(&linkFrozen,1);",
        """      incident.push({s.seq,start,pickedUs,offBegin,offEnd,sampleUs,adoptedAt,
                     receivedBatch,got?cmd.seq:0u,got?cmd.sourceUs:0u,commandRxUs,
                     prior,priorSource,priorCheck,incidentFlags,
                     uint32_t(atomic_get(&registeredSession)),reconnects,0u},linkProbe.sealed);
      if (linkProbe.sealed) atomic_set(&linkFrozen,1);""",
    )
    s = replace(
        s,
        "      ++delivery.rejected;",
        """      if (m2rt::recording) incident.reject(bootReportSeq);
      ++delivery.rejected;""",
    )
    ino.write_text(s)
    page = output / "m2_page_trace.h"
    page.write_text(
        replace(
            page.read_text(),
            "    } else {\n        end = B + m2capture::Width;",
            """    } else if (start >= m2incident::Offset) {
        constexpr auto base = m2incident::Offset;
        if (readCapture(base)!=m2incident::Magic) return false;
        const auto rows=readCapture(base+3);
        if (!rows || rows>m2incident::Capacity) return false;
        end=base+m2incident::Header+m2incident::Width*rows;
    } else {
        end = B + m2capture::Width;""",
        )
    )

    m2_disarm_bus.stage(output)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    stage(args.source, args.output)
