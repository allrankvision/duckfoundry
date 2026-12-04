"""Compare a run with the previous comparable run, keeping the original evidence."""

import json
from pathlib import Path


def write_report(directory: Path, summary: dict):
    comparable = ("scenario", "body", "source")
    previous = None
    candidates = sorted(
        directory.parent.glob("*/run.json"),
        key=lambda path: path.stat().st_mtime_ns,
        reverse=True,
    )
    for candidate in candidates:
        if candidate.parent == directory:
            continue
        old = json.loads(candidate.read_text())
        if old.get("status") in ("passed", "failed") and all(
            old.get(key) == summary.get(key) for key in comparable
        ):
            previous = old
            break
    events = directory / "events.jsonl"
    count = 0
    checks = []
    if events.exists():
        for line in events.read_text().splitlines():
            event = json.loads(line)
            count += 1
            name = event.get("event", event.get("checkpoint", ""))
            if name and name not in ("input", "feedback", "status"):
                checks.append(name)
    result = {
        "run": directory.name,
        "status": summary["status"],
        "events": count,
        "checkpoints": checks,
        "comparison": "first",
    }
    if previous:
        result.update(
            previous=previous.get("id"),
            comparison=f"{previous['status']} → {summary['status']}",
        )
    if "error" in summary:
        result["first_failure"] = summary["error"]
    (directory / "report.json").write_text(
        json.dumps(result, ensure_ascii=False, indent=2)
    )
    return result
