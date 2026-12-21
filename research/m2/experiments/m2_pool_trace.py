"""Stage M2W4 only on a disposable, local DISARM diagnostic build."""

import argparse
from pathlib import Path

if __package__:
    from . import m2_incident_trace as base
else:
    import m2_incident_trace as base


def stage(source, output):
    base.stage(source, output)
    header = Path(__file__).with_suffix(".h")
    (output / header.name).write_bytes(header.read_bytes())
    seat = output / "measured_seat_session.h"
    seat.write_text(
        base.replace(
            seat.read_text(),
            "static m2window::Log windowLog;",
            '#include "m2_pool_trace.h"\nstatic m2pool::Log windowLog;',
        )
    )
    ino = output / "sketch.ino"
    report = "      m2rt::report(bootReportSeq,channel,attempts,ok,first,reason,firstRoom,packet[0],"
    ino.write_text(
        base.replace(
            ino.read_text(),
            report,
            "      if(m2rt::recording) windowLog.finish(bootReportSeq,channel,attempts,reason);\n"
            + report,
        )
    )
    patch_pages(output / "m2_page_trace.h")


def patch_pages(page):
    # Replace only the W1 page range on this copy. The fixed length includes
    # the central zero gap and the reverse-growing auxiliary prefix.
    page.write_text(
        base.replace(
            page.read_text(),
            """        if (readCapture(W) != m2window::Magic) return false;
        const auto rows = readCapture(W + 5);
        if (rows > m2window::Capacity || readCapture(W + 6) || readCapture(W + 7))
            return false;
        end = W + m2window::Header + m2window::Width * rows;""",
            """        if (readCapture(W) != m2pool::Magic) return false;
        const auto counts = readCapture(W + 1);
        if ((counts >> 16) || (counts & 255) + ((counts >> 8) & 255) > m2window::Capacity)
            return false;
        end = C;""",
        )
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    stage(args.source, args.output)
