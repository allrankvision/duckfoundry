"""Build a local, isolated, read-only M2R1, M2L1, M2Q1, M2X1, M2J1, M2J2 or M2C3 stock comparison archive."""

import argparse
import io
import json
import zipfile
from pathlib import Path

if __package__:
    from . import m2_refusal_preflight as probe
else:
    import m2_refusal_preflight as probe


MODULES = ("m2_stock_match", "m2_router_inventory", "m2_refusal_preflight")


def build(report, *, stream=False):
    inventory = probe.manifest(report)
    raw = json.dumps(inventory, sort_keys=True, separators=(",", ":"))
    guard = """import sys
if not (sys.flags.isolated and sys.flags.no_site and sys.dont_write_bytecode):
    raise SystemExit("use python3 -I -B -S")
"""
    main = f"""import m2_refusal_preflight
raise SystemExit(m2_refusal_preflight.main({raw!r}))
"""
    sources = {name: Path(__file__).with_name(name + ".py").read_bytes() for name in MODULES}
    if stream:
        # Only package the same three local readers as the zipapp. No imports
        # from the inspected release, temporary files or target-side unpacking.
        lines = [guard, "import types"]
        for name, data in sources.items():
            lines.extend([
                f"module = sys.modules[{name!r}] = types.ModuleType({name!r})",
                f"exec({data!r}, module.__dict__)",
            ])
        return ("\n".join(lines) + "\n" + main).encode("ascii")
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as out:
        out.writestr(zipfile.ZipInfo("__main__.py"), guard + main)
        for name, data in sources.items():
            out.writestr(zipfile.ZipInfo(name + ".py"), data)
    return buf.getvalue()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("report", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--stream", action="store_true", help="Generate stdin for python3 -I -B -S -")
    args = parser.parse_args()
    data = build(args.report.read_text(), stream=args.stream)
    with args.output.open("xb") as f:
        f.write(data)
    print(probe.stock.sha(data))
