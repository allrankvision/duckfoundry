"""Compare paired knee PWM readings around logged servo events. Offline only."""

import argparse
import json
from collections import Counter
from pathlib import Path

from hardware_health import digest, interval

PHASE = {257: "rise", 258: "hold", 259: "descent", 260: "seated"}


def pwm(words):
    if (
        not isinstance(words, list)
        or len(words) != 2
        or not all(
            type(w) is int and 0 <= w <= 2047 and w & 1023 <= 1000 for w in words
        )
    ):
        return None
    # HD-1910 register 60. Bit 10 encodes direction; use only magnitude.
    return [round((w & 1023) / 10, 1) for w in words]


def quantile(a, x):
    return round(sum(v <= x for v in a) / len(a), 4) if a else None


def analyze(report, folder):
    events = []
    phases = Counter()
    for src in report["sources"]:
        if not src["added"] or not src["file"].endswith("trace.json"):
            continue
        data = (folder / src["file"]).read_bytes()
        if digest(data) != src["sha256"]:
            raise ValueError("Archive changed")
        log = json.loads(data)
        rows = [
            x
            for x in (log if isinstance(log, list) else log["events"])
            if x["kind"] == "feedback"
        ]
        if src["added"] != len(rows):
            raise ValueError("Partial trace duplicate requires canonical frame index")
        phases.update(
            PHASE.get(x.get("posture_status"), "unknown")
            for x in rows
            if x["enabled"] and x.get("servo_errors") is not None
        )
        for alarm in report["events"]:
            if alarm["source"] != src["group"]:
                continue
            j = report["motor_ids"].index(alarm["motor"])
            (idx,) = [
                i
                for i, x in enumerate(rows)
                if x["seq"] == alarm["seq"] and x["servo_errors"][j] == alarm["code"]
            ]
            frame = rows[idx]
            phase = frame.get("posture_status")
            controls = []
            for i in range(idx - 1, -1, -1):
                r = rows[i]
                if (
                    not interval(r, rows[i + 1])
                    or not r["enabled"]
                    or r.get("posture_status") != phase
                    or r["mask"] != 32767
                    or not r.get("servo_errors")
                    or any(r["servo_errors"])
                ):
                    break
                pair = pwm(r.get("knee_load_raw"))
                if pair is not None:
                    controls.append(pair)
            now = pwm(frame.get("knee_load_raw"))
            events.append(
                {
                    "motor": alarm["motor"],
                    "seq": frame["seq"],
                    "phase": PHASE.get(phase, "unknown"),
                    "knee_duty_pct": now,
                    "control_frames": len(controls),
                    "at_or_below_fraction": [
                        quantile([r[i] for r in controls], v) for i, v in enumerate(now)
                    ]
                    if now
                    else None,
                    "same_or_higher_both": sum(
                        a >= now[0] and b >= now[1] for a, b in controls
                    )
                    if now
                    else None,
                }
            )
    if len(events) != len(report["events"]):
        raise ValueError("Unmatched alarm")
    return {"phase_frames": phases, "events": events}


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("report", type=Path)
    cli.add_argument("out", type=Path)
    args = cli.parse_args()
    result = analyze(json.loads(args.report.read_text()), Path("runs"))
    with args.out.open("x") as f:
        json.dump(result, f, indent=2)
    print(result)
