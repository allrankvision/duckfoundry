"""Recheck a full powered series using saved local telemetry only."""

import argparse
import json
import sys
from pathlib import Path

from m2_bus_review import review

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("folder", type=Path)
folder = parser.parse_args().folder
out = review(folder, windows=True)
live = json.loads((folder / "live.json").read_bytes())
deploy = json.loads((folder / "deployment.json").read_bytes())
w = live["words"]
checks = {
    "series": w[3:7] == [5, 0, 5, 5]
    and out["completed_cycles"] == 5
    and len(out["cycles"]) == 5
    and w[8] == 5,
    "clean": not live["active"]
    and not live["on"]
    and deploy["unloaded"]
    and deploy["restored"]
    and deploy["clean"]
    and out["clean"],
    "gains": w[9:12] == [15 * w[6], 14 * w[6], 14 * w[6]] and w[15] == 0,
    "transport": not any(
        (
            out["alarms"],
            out["lost"],
            out["overruns"],
            w[20],
            w[28],
            live["power"]["health_bits"],
        )
    )
    and out["max_age_us"] <= 20000
    and out["max_period_us"] <= 20000,
}
for i, c in enumerate(out["cycles"]):
    v = c["windows"]
    checks[str(i + 1)] = bool(
        i < out["completed_cycles"]
        and c["phases"] == [257, 258, 259, 260, 265]
        and v["planned_release"]
        and c["tracking_deg"] <= 4
        and c["descent_m_s"] <= 0.10
        and v["qualified_stand_before_descent_us"] >= 10000000
        and min(v["qualified_seat_before_release_us"], v["low_after_release_us"])
        >= 3000000
    )
print(json.dumps(checks))
if not all(checks.values()):
    sys.exit(1)
