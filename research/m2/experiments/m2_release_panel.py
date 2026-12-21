"""Compare hip and knee peaks at identical simulated release states. No hardware."""

import json
import sys
from concurrent.futures import ProcessPoolExecutor
from itertools import product, repeat
from pathlib import Path

from m2_pair_model import jobs, pair, require, trial
from m2_release_axis import ANKLE_MODES, SCOPES


def panel(job, mode="full"):
    if mode == "selected":
        # Original contact solver. Repeat stock alongside the two winners
        # from the two independent fit directions, both at peak 12.
        configs = [("both", "nominal"), ("knee", "half"), ("knee", "three_quarters")]
    elif mode in ("full", "ankle"):
        configs = list(
            product(SCOPES, ANKLE_MODES if mode == "ankle" else ("nominal",))
        )
    else:
        raise ValueError("mode")
    records = []
    for fixed in (False, True):
        variants = [
            dict(
                scope=s,
                ankle=ankle,
                **trial(job, fixed=fixed, fine=True, scope=s, ankle=ankle),
            )
            for s, ankle in configs
        ]
        for r in variants[1:]:
            for key in ("state", "edge_us", "seated", "before", "engaged"):
                require(
                    r["fine"][key] == variants[0]["fine"][key], "pre-release change"
                )
        records.extend(variants)
    return records


if __name__ == "__main__":
    batch = pair.windows(Path(sys.argv[1]))
    require(sys.argv[2:] in ([], ["ankle"], ["selected"]), "unknown mode")
    mode = sys.argv[2] if len(sys.argv) > 2 else "full"
    tasks = (
        j
        for j in jobs(batch, "sensitivity")
        if not j[-1]
        and (mode == "full" or (j[4] == 1500000 and j[0].startswith("even65")))
    )
    with ProcessPoolExecutor(max_workers=4) as pool:
        for cases in pool.map(panel, tasks, repeat(mode)):
            for r in cases:
                print(json.dumps(r, allow_nan=False), flush=True)
