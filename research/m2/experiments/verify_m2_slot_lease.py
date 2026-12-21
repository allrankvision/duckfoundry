"""Offline only. Pair the C3 DISARM diagnostics with the single-file lease change.

Use independent stock references for the four lease inputs. The temporary
candidate and baseline share the exact same C3 firmware wrapper and host guard.
"""

import argparse
import json
import subprocess
import sys
import tempfile
from pathlib import Path

import m2_bundle_rehearsal as bundle
import m2_lease_candidate as lease
import m2_pack_preflight as pack
import m2_refusal_preflight as pre
import m2_restore_audit as audit
from m2_lease_timing import LITE
from m2_restore_audit import require, sha

EXTRA = (lease.ACCESS, "motion_calibration.py", "motion_feedback.py", "speech_mouth.py")
CHANGE = "python/" + lease.ACCESS


def pair(before, after, inventory):
    require(pre.verify(inventory)[0] == "M2C3", "C3 stock reference")
    require(
        lease.inventory(before) == inventory["regular"]
        and after.keys() == before.keys() | set(inventory["absent"]),
        "baseline scope",
    )
    src = lease.originals()
    for name, data in before.items():
        if name.startswith("python/"):
            require(src.get(name[7:]) == data, "different archived original")
    extra = {"python/" + name: src[name] for name in EXTRA}
    require(not extra.keys() & after.keys(), "lease path collision")
    stock, full = before | extra, after | extra
    expected = audit.inventory(lease.inventory(stock), {}, inventory["absent"])
    require(pre.verify(expected)[0] == "M2C3+lease", "wrong combined manifest")
    lite = full | {CHANGE: lease.candidate(full[CHANGE])}
    require(sha(lite[CHANGE]) == LITE and lite[CHANGE] != full[CHANGE], "lease build")
    source = src | {k[7:]: v for k, v in full.items() if k.startswith("python/")}
    return stock, full, lite, source, expected


def sweep(root, stock, expected):
    """Change one input at a time; validate the same isolated preflight as a stream."""
    root.mkdir()
    for name, data in stock.items():
        path = root / name
        path.parent.mkdir(exist_ok=True, parents=True)
        path.write_bytes(data)
    require(not pre.files(root, expected), "unexpected initial difference")
    for key, value in stock.items():
        path = root / key
        path.write_bytes(value + b"x")
        require(pre.files(root, expected) == {key: "modified"}, "missed change " + key)
        path.write_bytes(value)
    for key in expected["absent"]:
        path = root / key
        with path.open("xb"):
            pass
        require(
            pre.files(root, expected) == {key: "unexpected"}, "missed collision " + key
        )
        path.unlink()
    require(bundle.snapshot(root) == stock, "originals not restored")
    script = pack.build(json.dumps(expected), stream=True)
    site = root.parent / "empty-site"
    site.mkdir()
    result = subprocess.run(
        [sys.executable, "-I", "-B", "-S", "-", root, site, "--discover"],
        input=script,
        check=False,  # This fixture intentionally leaves Router and dependencies unknown.
        capture_output=True,
        timeout=15,
    )
    require(result.returncode == 1 and not result.stderr, "unexpected preflight result")
    obs = json.loads(result.stdout)
    require(
        obs["candidate"] == "M2C3+lease"
        and not obs["first"]["differences"]
        and obs["second"] is None
        and obs["hardware_clearance"] is False
        and set(obs["blockers"])
        == {
            "router_process_unverified",
            "router_arguments_unverified",
            "app_utils",
            "router_bridge",
        },
        "false clearance",
    )
    return {
        "modified": len(stock),
        "collisions": len(expected["absent"]),
        "preflight_sha256": sha(script),
        "unresolved": obs["blockers"],
    }


def exercise(trial, candidate, binding, base, archive, output, *, disk=True):
    output.mkdir()
    with tempfile.TemporaryDirectory() as t:
        root = Path(t).resolve()
        args = {"segments": True, "with_stages": "slot"}
        before, after, inv = bundle.assemble(
            trial, candidate, binding, base, root, **args
        )
        before, after = bundle.complete_baseline(before, after, inv, archive, **args)
        stock, full, lite, src, combined = pair(before, after, inv)
        # Verify actual package bytes after adding the one change. The gzip
        # envelope can carry another timestamp, compare the unwrapped firmware.
        work = root / "source"
        (work / "host" / lease.ACCESS).write_bytes(lite[CHANGE])
        manifest = work / "manifest.json"
        spec = json.loads(manifest.read_bytes())
        spec["host_files"][lease.ACCESS] = LITE
        manifest.write_text(json.dumps(spec))
        out = root / "paired"
        bundle.pack(work, base, out)
        patch = audit.backup(
            (out / "candidate.tar.gz").read_bytes(),
            json.loads((out / "files.json").read_bytes()),
        )
        require(
            audit.unpack_image(patch[audit.FW]) == audit.unpack_image(full[audit.FW]),
            "firmware changed",
        )
        meta = json.loads(patch[audit.META])
        require(
            meta
            == json.loads(full[audit.META]) | {"firmware_sha256": sha(patch[audit.FW])},
            "changed metadata",
        )
        # Keep the actual wrapper bytes for interruption and restore testing.
        lite.update({k: patch[k] for k in (audit.META, audit.FW)})
        require(
            stock | patch == lite
            and set(patch) == {k for k in lite if stock.get(k) != lite[k]},
            "different package",
        )
        report = lease._compare_tree(root / "compare", src)
        for arm, files in (("full", full), ("lite", lite)):
            pins = report["pins"][arm]
            require(
                all(
                    pins[k[7:]] == sha(v)
                    for k, v in files.items()
                    if k.startswith("python/")
                ),
                "different runtime files",
            )
            (output / (arm + ".json")).write_bytes(
                (root / "compare" / (arm + ".json")).read_bytes()
            )
        bundle.check_host(trial, lite)
        baseline = lease.build(root / "baseline")
        require(
            baseline["cases"] == report["cases"]
            and (root / "baseline/full.json").read_bytes()
            == (root / "compare/full.json").read_bytes(),
            "different guarded transitions",
        )
        result = {
            "guards": report,
            "expected_inventory": combined,
            "changed": len(patch),
            "package": lease.inventory(patch),
            "firmware": audit.SLOT_IMAGE,
            "memory_cases": audit.rehearse(stock, lite),
            "inputs": sweep(root / "copy", stock, combined),
            "hardware_clearance": False,
            "loaded_modules_verified": False,
        }
        if disk:
            result["temporary_disk_cases"] = bundle.disk_cases(
                stock, lite, combined, include_lease=True, **args
            )
        (output / "report.json").write_text(json.dumps(result, indent=2))
        return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("trial", "candidate", "binding", "base", "archive", "output"):
        parser.add_argument(name, type=Path)
    parser.add_argument("--skip-disk", dest="disk", action="store_false")
    r = exercise(**vars(parser.parse_args()))
    print(
        json.dumps(
            {
                k: v
                for k, v in r.items()
                if k not in ("expected_inventory", "guards", "package")
            }
            | {"guards": r["guards"]["cases"], "age": r["guards"]["heartbeat"]},
            indent=2,
        )
    )
