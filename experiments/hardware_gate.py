"""Read-only M2 admission check. Archived observations can withhold, never confer, clearance."""

import json
import time
from pathlib import Path

from m2_boot_survey import IDS

DEFAULT_PROFILE = (
    Path(__file__).resolve().parents[1] / "runs/hardware/duck-01/health.json"
)


def assess(path, device):
    try:
        now = time.time()
        report = json.loads(path.read_text())
        if (
            not isinstance(report, dict)
            or report.get("schema") != "duckfoundry.health/v1"
        ):
            raise ValueError
        if report["device"] != device:
            return ["hardware_device_mismatch"]
        motors = report["motors"]
        if (
            report["motor_ids"] != list(IDS)
            or not isinstance(motors, list)
            or [m["id"] for m in motors] != list(IDS)
            or not isinstance(report["blockers"], list)
            or not all(isinstance(b, str) and b for b in report["blockers"])
        ):
            raise ValueError
        reasons = list(report["blockers"])
        for state in ("FAULT", "SUSPECT", "DEGRADED", "UNKNOWN"):
            ids = [str(m["id"]) for m in motors if m["state"] == state]
            if ids:
                reasons.append(state.lower() + "_" + "_".join(ids))
        if any(
            m["state"] not in ("HEALTHY", "FAULT", "SUSPECT", "DEGRADED", "UNKNOWN")
            for m in motors
        ):
            raise ValueError
        start = report.get("reviewed_at_s")
        expiry = report.get("valid_until_s")
        if (
            type(start) not in (int, float)
            or type(expiry) not in (int, float)
            or not (0 < start <= now < expiry < float("inf"))
            or report.get("stand_allowed") is not True
            or report.get("coverage") != "current_review"
        ):
            reasons.append("no_current_clearance")
        return ["hardware_" + r for r in reasons]
    except (OSError, ValueError, TypeError, KeyError):
        return ["hardware_profile_missing_or_invalid"]
