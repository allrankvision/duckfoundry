"""Stage frozen M2G1 on the boot-bound, DISARM-only candidate. Offline only."""

import argparse
from pathlib import Path

import m2_retry_trace
import m2_runtime_stamp as stamp
import m2_terminal_boot
from m2_window_trace import LIB, replace

HEADER = Path(__file__).with_suffix(".h")


def patch_link(sketch):
    link = sketch / LIB
    # Leave the original 18-word M2W1 record unchanged. Only the temporary
    # snapshot has an extra field. Copy it before another attempt can run.
    window = link / "m2_window_trace.h"
    s = replace(window.read_text(), "struct Snapshot {", "struct Stored {")
    s = replace(
        s,
        "struct Attempt {",
        "struct Snapshot : Stored { uint32_t ackUs; };\nstruct Attempt {",
    )
    window.write_text(replace(s, "    Snapshot state;", "    Stored state;"))
    h = link / "seriallink/link.h"
    s = replace(
        h.read_text(),
        "m2window::Progress progress{};",
        "m2window::Progress progress{};\n    uint32_t lastAckUs=0;",
    )
    h.write_text(
        replace(
            s,
            "out.progress = progress;",
            "out.progress = progress;\n        out.ackUs = lastAckUs;",
        )
    )
    cpp = link / "seriallink/link.cpp"
    s = replace(
        cpp.read_text(),
        '#include "link.h"',
        '#include "link.h"\nextern "C" uint32_t m2AckClock();',
    )
    s = replace(s, "progress = {};", "progress = {};\n    lastAckUs = 0;")
    cpp.write_text(
        replace(
            s,
            "progress.ackMs = now;",
            "progress.ackMs = now;\n            lastAckUs = m2AckClock();",
        )
    )
    (sketch / HEADER.name).write_bytes(HEADER.read_bytes())


def patch_send(s):
    s = m2_retry_trace.instrument(s)
    s = replace(
        s,
        "        if(attempts==1) {first=reason;",
        """        auto* decision=m2rt::recording ?
            gateLog.add(bootReportSeq,channel,attempts,reason,since,window.ackUs) : nullptr;
        if(attempts==1) {first=reason;""",
    )
    return replace(
        s,
        "auto& gate=m2retry::begin(bootReportSeq,channel,attempts,reason);",
        "m2gates::Gate gate{decision};",
    )


DECLARE = """
#include "m2_retry_board.h"
static m2gates::Log gateLog;
extern "C" uint32_t m2AckClock(){return micros();}
"""


def stage(source, output):
    old, _ = m2_terminal_boot.stage(source, output)
    patch_link(output)
    ino = output / "sketch.ino"
    s = patch_send(replace(ino.read_text(), old, stamp.ZERO))
    s = replace(
        s,
        "static uint32_t readCapture(uint32_t i) {",
        DECLARE + "static uint32_t readCapture(uint32_t i) {",
    )
    s = replace(
        s,
        "    if(i>=m2cost::Offset)",
        """    if(i>=m2gates::Offset)return gateLog.read(i-m2gates::Offset,windowLog,m2boot::id);
    if(i>=m2cost::Offset)""",
    )
    s = replace(
        s,
        '#include "m2_page_trace.h"',
        'static_assert(m2terminal::Offset+m2terminal::Words==m2gates::Offset);\n#include "m2_page_trace.h"',
    )
    ino.write_text(s)
    page = output / "m2_page_trace.h"
    page.write_text(
        replace(
            page.read_text(),
            "    } else if(start >= m2cost::Offset){",
            """    } else if(start >= m2gates::Offset){
        constexpr auto base=m2gates::Offset;
        if(readCapture(base)!=m2gates::Magic)return false;
        const auto rows=readCapture(base+3);
        if(rows>m2gates::Capacity)return false;
        end=base+m2gates::Header+m2gates::Width*rows;
    } else if(start >= m2cost::Offset){""",
        )
    )
    new = stamp.index(output)
    ino.write_text(replace(s, stamp.ZERO, new))
    return new, stamp.index(output)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    print(*stage(args.source, args.output))
