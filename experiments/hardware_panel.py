"""Render a standalone, local-only diagnostic dashboard."""

import json
from pathlib import Path


def render(report):
    template = Path(__file__).with_name("hardware_panel.html").read_text()
    data = {
        k: report[k]
        for k in ("device", "motors", "history", "events", "reference", "runs")
    }
    names = {
        s["group"]: s["file"]
        .replace("m2-dec13-live/", "")
        .replace("/trial/trace.json", "")
        .replace("/trace.json", "")
        for s in report["sources"]
        if s["added"]
    }
    names["idle-survey16"] = "卸力采样 · 16"
    data.update(names=names)
    return template.replace(
        "__DATA__",
        json.dumps(data, ensure_ascii=False, allow_nan=False).replace("<", "\\u003c"),
    )


if __name__ == "__main__":
    import argparse

    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("report", type=Path)
    cli.add_argument("output", type=Path)
    args = cli.parse_args()
    with args.output.open("x", encoding="utf8") as dest:
        dest.write(render(json.loads(args.report.read_text())))
