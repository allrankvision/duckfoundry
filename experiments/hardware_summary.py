"""Release aggregate measurements without capture paths or device identifiers."""

import argparse
import json
from pathlib import Path


def export(data):
    if data["coverage"] != "archived_only" or data["stand_allowed"] is not False:
        raise ValueError("Only archived observations are supported")
    groups = {r["source"]: f"batch-{i:02}" for i, r in enumerate(data["runs"], 1)}

    def fields(record, keys):
        return {key: record[key] for key in keys.split() if key in record}

    out = fields(
        data, "schema motor_ids coverage stand_allowed blockers history motors"
    )
    out.update(
        device="duck-01",
        reference=groups[data["reference"]],
        runs=[],
        events=[],
        sources=[],
    )
    for r in data["runs"]:
        name = groups[r["source"]]
        run = fields(
            r,
            "frames missing_codes breaks powered_us idle_us host_late imu_unverified bad_mask tracking_p95_deg",
        )
        out["runs"].append(dict(run, source=name))
        out["sources"].append({"group": name, "file": name, "added": r["frames"]})
    for e in data["events"]:
        record = fields(
            e,
            "motor seq new_bits code powered evidence root_cause status voltage_v temp_c history_match context",
        )
        out["events"].append(dict(record, source=groups[e["source"]]))
    return out


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("report", type=Path)
    cli.add_argument("output", type=Path)
    args = cli.parse_args()
    summary = export(json.loads(args.report.read_text()))
    with args.output.open("x") as f:
        json.dump(summary, f, allow_nan=False, indent=2)
        f.write("\n")
