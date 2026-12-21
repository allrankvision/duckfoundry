"""Reproduce synthetic interruption records from a pinned, unmodified policy."""
import hashlib
import json
import os
import subprocess
import tempfile
from pathlib import Path

from m2_exit_boundary import PINS

CASES = ("gap", "expiry", "link_down", "rising", "no_independent_stop",
         "disarm", "path_lost", "owner_stalled", "commit_stalled", "missing_readback")
CAUSES = ("none", "cancel", "link", "expired", "invalid", "session", "disarm", "local",
          "power", "uncommissioned", "unsupported", "deadline", "reversal", "confirmation")
STAGES = ("off", "capture", "transfer", "rise", "stand", "down", "seat", "release",
          "check", "invalid")
STATES = ("external", "start_return", "continue_return", "verify_off", "rejected_off",
          "trip", "await_sample")


def replay(policy):
    raw = policy.read_bytes()
    if hashlib.sha256(raw).hexdigest() != PINS["m2_exit_policy.h"]:
        raise ValueError("unexpected policy")
    with tempfile.TemporaryDirectory() as root:
        work = Path(root)
        (work / "m2_exit_policy.h").write_bytes(raw)
        (work / "fixture.cpp").write_bytes(Path(__file__).with_suffix(".cpp").read_bytes())
        subprocess.run([os.environ.get("CXX", "c++"), "-std=c++17", "-DM2_OFFLINE_REPLAY",
                        "fixture.cpp", "-o", "fixture"], cwd=work, check=True)
        lines = subprocess.check_output(["./fixture"], cwd=work, text=True).splitlines()
    records = []
    for line in lines:
        start, case, cause, hard, stage, at, seq, age, state, last, end, terminal_at = map(int, line.split())
        records.append(dict(
            source="synthetic", case=CASES[case], start_us=start,
            revoked=CAUSES[cause], hard=CAUSES[hard],
            revoked_after_us=at if cause else None, revoked_stage=STAGES[stage] if cause else None,
            last_seq=seq if cause else None, source_age_us=age if cause else None,
            last_policy_state=STATES[state], last_call_us=last, observed_until_us=end,
            terminal=STATES[state] if terminal_at else "unknown" if end > last else "not_terminated",
            terminal_after_us=terminal_at or None,
            physical_off="unknown", hardware_clearance=False,
        ))
    return records


if __name__ == "__main__":
    print(json.dumps(replay(Path(os.environ["M2_EXIT_POLICY"])), indent=2))
