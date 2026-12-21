"""Stage the extra read-only M2P1 route on a fresh, pinned DISARM copy."""

import argparse
from pathlib import Path

if __package__:
    from . import m2_capture_trace as binding
else:
    import m2_capture_trace as binding


def stage(source, output):
    binding.stage(source, output)
    header = Path(__file__).with_suffix(".h")
    (output / header.name).write_bytes(header.read_bytes())
    ino = output / "sketch.ino"
    replace = binding.consume.replace
    s = replace(
        ino.read_text(),
        "static void receiveCommand(",
        '#include "m2_page_trace.h"\n\nstatic void receiveCommand(',
    )
    ino.write_text(
        replace(
            s,
            '  provideRoute("duck_m2_tag", bindCapture);',
            '  provideRoute("duck_m2_tag", bindCapture);\n  provideRoute("duck_m2_page", m2page::read);',
        )
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    stage(args.source, args.output)
