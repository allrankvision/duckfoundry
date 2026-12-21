"""Compare one archived seat branch with a host-only sticky-fault variation."""

import json
import os
import subprocess
import tempfile
from pathlib import Path

from m2_host_timing import change
from m2_restore_audit import tree
from m2_stock_expiry import BASE

PIN = "194e0b1976080e3f29cd53ec7d6b0e9f45f872cb6ea57a58ccf82109038dddfb"


def compare(*, renewal=False):
    files = tree(BASE, PIN)
    ino = files["sketch/sketch.ino"].decode()
    start = ino.index("    if (measuredSeat.engaged() || (got &&")
    end = ino.index("    if (got && !busTaken)", start)
    session = files["sketch/measured_seat_session.h"].decode()
    output = {}
    with tempfile.TemporaryDirectory() as d:
        folder = Path(d)
        branch = ino[start:end]
        for sticky, name in enumerate(("stock", "guarded" if renewal else "sticky")):
            body = branch
            if sticky and renewal:
                body = change(
                    body,
                    "if (measuredSeat.recovering()) {",
                    """const unsigned expired = measuredSeat.renewalFault(
          start, pulse, pulse ? cmd.seq : 0, acceptedSeq, pulse ? cmd.sourceUs : 0);
      if (expired) {
        measuredSeat.fail(expired);
      } else if (measuredSeat.recovering()) {""",
                )
            (folder / "seat_branch.inc").write_text(body)
            text = session
            if sticky:
                text = change(
                    text,
                    "latched_ = dirty_ != 0;",
                    "latched_ = latched_ || dirty_ != 0;",
                )
            if sticky and renewal:
                check = Path(__file__).with_name("m2_renewal.inc").read_text()
                text = change(text, "  void off() {", check + "  void off() {")
            (folder / "measured_seat_session.h").write_text(text)
            exe = folder / name
            subprocess.run(
                [
                    os.getenv("CXX", "c++"),
                    "-std=c++17",
                    "-O2",
                    "-DM2_OFFLINE_REPLAY",
                    f"-DM2_STICKY={sticky}",
                    f"-DM2_RENEWAL={int(renewal)}",
                    "-I",
                    d,
                    "-I",
                    str(BASE),
                    str(Path(__file__).with_suffix(".cpp")),
                    "-o",
                    str(exe),
                ],
                check=True,
            )
            raw = subprocess.check_output([str(exe)], text=True)
            output[name] = [
                [kind, *map(int, values)]
                for kind, *values in (r.split() for r in raw.splitlines())
            ]
    return output


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--renewal", action="store_true")
    print(json.dumps(compare(renewal=parser.parse_args().renewal)))
