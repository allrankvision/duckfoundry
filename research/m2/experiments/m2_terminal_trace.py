"""Separate offline DISARM build. Original command bytes and control guards unchanged."""

import argparse
from pathlib import Path

import m2_runtime_stamp as stamp
from m2_tick_cost import replace


def stage(source, output):
    old, _ = stamp.stage(source, output)
    header = Path(__file__).with_suffix(".h")
    (output / header.name).write_bytes(header.read_bytes())
    ino = output / "sketch.ino"
    s = replace(ino.read_text(), old, stamp.ZERO)
    s = replace(
        s,
        '#include "m2_page_trace.h"',
        '''
#include "m2_terminal_trace.h"
static_assert(m2cost::Offset+m2cost::Words==m2terminal::Offset);
static m2terminal::Trace terminalTrace;
static bool terminalSnapshot(uint32_t *out){
  if(k_mutex_lock(&commandMu,K_NO_WAIT)!=0)return false;
  const bool ok=bridgeSessionReady() && terminalTrace.snapshot(
      atomic_get(&registeredSession),atomic_get(&bridgeReconnects),out);
  k_mutex_unlock(&commandMu);
  return ok;
}
#include "m2_page_trace.h"''',
    )
    s = replace(
        s,
        "  auto *writeRow=valid ?",
        """  if(valid && capture.closed && capture.words[0]==m2capture::Magic)
    terminalTrace.receive(cmd.seq,cmd.sourceUs,origin,atomic_get(&bridgeReconnects),latestCommandRxUs);
  auto *writeRow=valid ?""",
    )
    s = replace(
        s,
        "    const uint32_t pickedUs=micros();",
        """    const uint32_t pickedUs=micros();
    const bool terminalPicked=got && !cmd.sourceUs &&
      terminalTrace.select(cmd.seq,cmd.sourceUs,commandRxUs,seq+1u,pickedUs,receivedBatch);""",
    )
    s = replace(
        s,
        "      acceptedSeq=cmd.seq;haveCommand=true;lastCommandUs=start;",
        """      acceptedSeq=cmd.seq;haveCommand=true;lastCommandUs=start;
      if(terminalPicked) terminalTrace.adopted(micros());""",
    )
    ino.write_text(s)
    page = output / "m2_page_trace.h"
    page.write_text(
        replace(
            page.read_text(),
            "    if (!bound(p + 4) || !validSpan(start, count)) return {};",
            """    if(start==m2terminal::Offset){
        if(count!=m2terminal::Words || !bound(p+4)) return {};
        uint32_t words[m2terminal::Words]{};
        if(!terminalSnapshot(words) || !bound(p+4)) return {};
        Reply reply{};
        __builtin_memcpy(reply.data(),p,Header);
        for(unsigned i=0;i<count;i++)
            for(unsigned j=0;j<4;j++)
                reply[Header+4*i+j]=uint8_t(words[i]>>(8*j));
        return reply;
    }
    if (!bound(p + 4) || !validSpan(start, count)) return {};""",
        )
    )
    new = stamp.index(output)
    ino.write_text(replace(ino.read_text(), stamp.ZERO, new))
    return new, stamp.index(output)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("source", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    print(*stage(args.source, args.output))
