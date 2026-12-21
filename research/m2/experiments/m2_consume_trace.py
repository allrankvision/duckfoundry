"""Stage a new offline rt02 copy with both M2W1 and M2C1."""

import argparse
from pathlib import Path

if __package__:
    from . import m2_window_trace as window
else:
    import m2_window_trace as window

replace = window.replace
HEADER = Path(__file__).with_suffix(".h")


def stage(source, output):
    window.stage(source, output)
    session = output / "measured_seat_session.h"
    text = replace(
        session.read_text(),
        "static m2window::Log windowLog;",
        """
#include "m2_consume_trace.h"
static m2consume::Log consumeLog;
static m2window::Log windowLog;
constexpr unsigned windowWords=m2window::Header+m2window::Width*m2window::Capacity;
static_assert(277+windowWords==2013, "M2C1 offset");""",
    )
    session.write_text(
        replace(
            text,
            "return j<m2rt::Words ? m2rt::m[j] : windowLog.read(j-m2rt::Words);",
            """if (j<m2rt::Words) return m2rt::m[j];
      const uint32_t n=j-m2rt::Words;
      return n<windowWords ? windowLog.read(n) : consumeLog.read(n-windowWords);""",
        )
    )
    (output / HEADER.name).write_bytes(HEADER.read_bytes())

    path = output / "sketch.ino"
    s = replace(
        path.read_text(),
        "  CommandPacket cmd;\n  bool valid",
        "  const uint32_t entryUs=micros();\n  CommandPacket cmd;\n  bool valid",
    )
    s = replace(
        s,
        "  k_mutex_lock(&commandMu, K_FOREVER);\n  if (valid",
        """  const uint32_t writeWaitUs=micros();
  k_mutex_lock(&commandMu, K_FOREVER);
  if (valid""",
    )
    s = replace(
        s,
        """  else ++invalidCommands;
  k_mutex_unlock(&commandMu);""",
        """  else ++invalidCommands;
  auto *writeRow=valid ? consumeLog.reserveWrite() : nullptr;
  if (writeRow) {
    writeRow->rxUs=latestCommandRxUs;
    auto *traceLink=atomic_get(&bridgeReady) ? Bridge.getLinkTransport() : nullptr;
    writeRow->session=traceLink ? traceLink->session() : UINT32_MAX;
    writeRow->reconnects=atomic_get(&bridgeReconnects);
  }
  k_mutex_unlock(&commandMu);
  if (writeRow) {
    writeRow->seq=cmd.seq;
    writeRow->sourceUs=cmd.sourceUs;
    writeRow->entryUs=entryUs;
    writeRow->beforeLockUs=writeWaitUs;
    atomic_inc(&consumeLog.completed);
  }""",
    )
    s = replace(
        s,
        "    uint32_t commandRxUs = 0;",
        """    uint32_t commandRxUs = 0;
    const uint32_t takeWaitUs=micros();""",
    )
    s = replace(
        s,
        "    const uint32_t bad = invalidCommands;",
        """    auto *takeRow=consumeLog.reserveTake(seq+1u,got);
    if (takeRow) {
      takeRow->takeUs=micros();
      auto *traceLink=atomic_get(&bridgeReady) ? Bridge.getLinkTransport() : nullptr;
      takeRow->session=traceLink ? traceLink->session() : UINT32_MAX;
    }
    const uint32_t bad = invalidCommands;""",
    )
    s = replace(
        s,
        "    if (imuNeedsDisarm && got) {",
        """    const bool needsBefore=imuNeedsDisarm;
    if (imuNeedsDisarm && got) {""",
    )
    s = replace(
        s,
        """      acceptedSeq=cmd.seq;haveCommand=true;lastCommandUs=start;
    }""",
        """      acceptedSeq=cmd.seq;haveCommand=true;lastCommandUs=start;
      if (takeRow) {
        takeRow->adoptUs=micros();
        takeRow->acceptedSeq=acceptedSeq;
        takeRow->flags=2u;
      }
    }
    if (takeRow) {
      takeRow->tick=seq+1u;
      takeRow->startUs=start;
      takeRow->beforeLockUs=takeWaitUs;
      takeRow->batch=receivedBatch;
      takeRow->flags |= (takeRow->selectedEvent ? 1u:0u) | (imuFresh ? 4u:0u)
                       | (needsBefore ? 8u:0u) | (imuNeedsDisarm ? 16u:0u);
      if (consumeLog.h[6]==m2consume::Capacity) atomic_set(&consumeLog.sealed,1);
    }""",
    )
    path.write_text(s)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    stage(args.source, args.output)
