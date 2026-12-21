"""Compare two explicit offline site directories. No import path inference or I/O to a device."""

import argparse
import json
from pathlib import Path

import m2_stock_match as stock
from verify_m2_app import BRICKS_0131


def inspect_site(site):
    owners = stock.discover(site)
    results = {}
    for package, pins in stock.PINS.items():
        alternate = BRICKS_0131 if package == "app_utils" else {}
        observed = {}
        for leaf in sorted(pins.keys() | alternate.keys()):
            try:
                data = stock.read(site, f"arduino/{package}/{leaf}")
            except FileNotFoundError:
                # The site exists but the module's parent directory need not exist.
                continue
            if data is not None:
                observed[leaf] = stock.sha(data)
        candidates = owners[package]
        row = {
            "files": observed,
            "stock_subset_matches": all(observed.get(k) == v for k, v in pins.items()),
            "arduino_record_claimants": len(candidates),
        }
        if alternate:
            row["bricks_0131_subset_matches"] = observed == alternate
        if len(candidates) == 1:
            metadata = stock.library(site, package, candidates[0])
            if any(observed.get(k) != v for k, v in metadata["modules"].items()):
                raise ValueError("module changed between reads")
            # RECORD verification covers only the original pinned subset, not utils.py.
            row["stock_subset_metadata"] = metadata
        results[package] = row
    return results


def compare(venv, base):
    if venv.samefile(base):
        raise ValueError("distinct sites required")
    sites = {"venv": venv, "base": base}
    layers = {name: inspect_site(path) for name, path in sites.items()}
    if layers != {name: inspect_site(path) for name, path in reversed(sites.items())}:
        raise ValueError("snapshot changed")
    return {
        "layers": layers,
        "multiple_locations": [
            pkg for pkg in stock.PINS if all(layer[pkg]["files"] for layer in layers.values())
        ],
        "loaded_version_verified": False,
        "hardware_clearance": False,
    }


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("venv", type=Path)
    cli.add_argument("base", type=Path)
    args = cli.parse_args()
    print(json.dumps(compare(args.venv, args.base), indent=2, sort_keys=True))
