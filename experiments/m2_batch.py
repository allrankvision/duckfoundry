"""Combine the MCU verdicts and readings. Only the firmware can accept a cycle."""

import argparse
import csv
import json
import math
from itertools import pairwise
from pathlib import Path

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("archive", type=Path)
parser.add_argument(
    "output", type=Path, help="New directory for the two summary tables"
)
parser.add_argument("trials", nargs="+")
args = parser.parse_args()
p = args.archive
here = args.output
items = []
totals = []
names = args.trials
if len(set(names)) != len(names):
    parser.error("duplicate trial")
for n in names:
    d = p / n
    a = json.loads((d / "windows.json").read_bytes())[n]
    live = json.loads((d / "live.json").read_bytes())
    deploy = json.loads((d / "deployment.json").read_bytes())
    rows = json.loads((d / "trace.json").read_bytes())["rows"]
    if not (deploy["restored"] and deploy["unloaded"] and deploy["clean"]):
        raise ValueError(f"{n}: incomplete cleanup")
    if deploy["completed"] != a["completed_cycles"]:
        raise ValueError(f"{n}: mismatched counts")
    if len(rows) != a["frames"] or len(a["cycles"]) != live["words"][6]:
        raise ValueError(f"{n}: incomplete data")
    totals.append(
        {
            "trial": n,
            "frames": len(rows),
            "repeated_imu": sum(v["imu_us"] == u["imu_us"] for u, v in pairwise(rows)),
            "gaps": a["lost"],
            "overruns": a["overruns"],
            "alarms": a["alarms"],
            "max_imu_age_ms": a["max_age_us"] / 1000,
            "min_loaded_v": live["power"]["min_on_decivolts"] / 10,
            "min_id": live["power"]["min_on_id"],
            "min_seq": live["power"]["min_on_seq"],
            "completed": a["completed_cycles"],
            "mcu_error": a["fault"],
            "off_confirmations": a["off_reads"],
            "gain_verifications": a["gains_verified"],
            "gain_restore_ops": a["gains_restored"],
        }
    )
    for j, c in enumerate(a["cycles"], 1):
        z = c["windows"]
        end = c["end"]
        off = [r for r in rows if r["seq"] > end][:30]
        if len(off) != 30 or any(r["enabled"] for r in off):
            raise ValueError(f"{n}: missing off samples")
        peak = max(math.hypot(*r["gyro_corrected"]) for r in off)
        items.append(
            {
                "trial": n,
                "cycle": j,
                "accepted": int(j <= a["completed_cycles"]),
                "first": c["start"],
                "last": end,
                "hold": int(258 in c["phases"]),
                "standing_best_s": c["stand_us"] / 1e6,
                "standing_tail_s": z["qualified_stand_before_descent_us"] / 1e6,
                "controlled_descent": int(259 in c["phases"] and z["planned_release"]),
                "down_peak_m_s": round(c["descent_m_s"], 5) if c["descent_m_s"] else "",
                "seated_s": z["qualified_seat_before_release_us"] / 1e6,
                "off_low_s": z["low_after_release_us"] / 1e6,
                "peak_off_dps": round(peak, 3),
                "tracking_deg": round(c["tracking_deg"], 4),
                "max_body_tilt": round(z["max_tilt_deg"], 4),
                "final_body_tilt": round(z["final_tilt_deg"], 4),
            }
        )
here.mkdir()
for k, b in [("trials", totals), ("cycles", items)]:
    with open(here / (k + ".csv"), "w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(b[0]), lineterminator="\n")
        writer.writeheader()
        writer.writerows(b)
print({k: sum(x[k] for x in items) for k in ["accepted", "hold", "controlled_descent"]})
print({k: sum(x[k] for x in totals) for k in ["frames", "gaps", "overruns", "alarms"]})
print(
    len(items),
    max(x["down_peak_m_s"] or 0 for x in items),
    max(x["tracking_deg"] for x in items),
)
