"""Review one complete private RAM sweep. A record does not attest its origin."""

import argparse
import json
import struct
from pathlib import Path

ROW = struct.Struct("<119I")
DONE = 6


def review(raw):
    if len(raw) != 4096 * ROW.size:
        raise ValueError("incomplete sweep")
    seen = set()
    groups = {}
    for status, start, chunk, guarded, n, baseline, *elapsed in ROW.iter_unpack(raw):
        case = start, chunk, guarded
        if (
            status != DONE
            or start >= 1024
            or chunk not in (1, 8)
            or guarded not in (0, 1)
            or n != (113 if chunk == 1 else 15)
            or any(elapsed[n:])
            or not any(elapsed[:n])
            or case in seen
        ):
            raise ValueError(f"invalid timing record {case}")
        seen.add(case)
        label = f"{chunk}/{'check' if guarded else 'plain'}/{'wrap' if start + 113 > 1024 else 'linear'}"
        stats = groups.setdefault(
            label,
            {
                "packets": 0,
                "max_baseline": 0,
                "max_initial": 0,
                "max_later": 0,
                "max_sum": 0,
            },
        )
        stats["packets"] += 1
        stats["max_baseline"] = max(stats["max_baseline"], baseline)
        stats["max_initial"] = max(stats["max_initial"], elapsed[0])
        stats["max_later"] = max(stats["max_later"], max(elapsed[1:n]))
        stats["max_sum"] = max(stats["max_sum"], sum(elapsed[:n]))
    return {
        "units": "raw cycles including reads",
        "origin_verified": False,
        "hardware_clearance": False,
        "groups": groups,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("file", type=Path)
    print(json.dumps(review(parser.parse_args().file.read_bytes()), indent=2))
