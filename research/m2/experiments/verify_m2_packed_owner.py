"""Offline J2/C3 owner rehearsal from freshly assembled bytes, never a device service."""

import argparse
import json
import subprocess
import sys
import tempfile
from pathlib import Path

import m2_bundle_rehearsal as bundle
from m2_restore_audit import require, sha

# Only the parent writes these files. Isolate each run from previous imports.
# Retain the original test's mocked UI, peripherals and in-memory transport.
CHILD = r"""
import json,sys
from pathlib import Path
from unittest.mock import patch
root,tests,exe,out=map(Path,sys.argv[1:5])
case,mode,bricks,failure=sys.argv[5:9]
expected=json.loads(sys.stdin.read())
# The fixture restores sys.modules between trials. Observe actual module
# execution, including imports removed by mock context cleanup.
import hashlib
executed=set()
def record(event,args):
    if event!="exec" or args[0].co_name!="<module>":
        return
    path=Path(args[0].co_filename)
    if path.name in expected:
        if path.parent==tests or hashlib.sha256(path.read_bytes()).hexdigest()!=expected[path.name]:
            raise RuntimeError("unpacked module "+path.name)
        executed.add(path)
sys.addaudithook(record)
sys.path[:0]=[str(root),str(tests)]
if case=="missing":
    __import__('m2_slot_match' if mode=='slot' else 'm2_first_reader')
    raise RuntimeError("unexpected fallback")
import m2_bundle_rehearsal as bundle
import m2_shadow_load as shadow
from test_m2_startup_query import run_owner
from m2_restore_audit import sha,require
framework=None
if bricks:
    from verify_m2_app import load
    _,framework=load(Path(bricks),bricks_0131=True)
host={name:(root/name).read_bytes() for name in expected}
require({name:sha(blob) for name,blob in host.items()}==expected,"packed host mismatch")
# The shadow loader normally regenerates a different offline verifier and
# stages only the base reader set. Supply the assembled owner exactly once.
copied={}
original=shadow.runtime
def capture(*args,**kwargs):
    lib=original(*args,**kwargs)
    for name,digest in expected.items():
        path=lib.folder/name
        if path.is_file():
            require(sha(path.read_bytes())==digest,"different staged module "+name)
            copied[name]=path
    return lib
shadow.runtime=capture
def use_packed(*args,**kw):
    return host.copy()
def verify_service(stock,staged):
    require(staged==host,"service drift")
with patch.object(bundle,"host_files",side_effect=use_packed) as load, \
     patch.object(bundle,"service_files",side_effect=verify_service) as service:
    run_owner(exe,out,mode,lost=case!="normal",
              slot_fault="changed" if case=="rewrite" else case if mode=="slot" else "",
              failure=failure,framework=framework)
    load.assert_called_once()
    service.assert_called_once()
required={"m2_stop_fence","m2_stop_lifecycle","controller","posture_controller",
          "m2_host_timing","m2_capture_reader","m2_first_reader","m2_readout"}
if mode=="slot":
    required.update(("m2_slot_profile","m2_slot_drain","m2_slot_reader","m2_slot_match"))
if case!="changed":
    required.update(("m2_router_archive","m2_rx_join","m2_budget_reader"))
loaded=set()
for path in executed:
    require(path.parent==root or path==copied.get(path.name),"unknown source "+str(path))
    loaded.add(path.stem)
require(required<=loaded,"missing modules: "+str(required-loaded))
print("packed="+json.dumps(sorted(loaded)))
"""

REVIEW = r"""
import sys,json
from pathlib import Path
sys.path.insert(0,sys.argv[1])
import m2_router_archive as archive
d=Path(sys.argv[2])
m=json.loads((d/"external.json").read_bytes())
r=archive.review(d/"receipt.zip",d/"receipt.router",m["tag"],m["boot"],
    startup=bytes.fromhex(m["startup"]),before=m["before"],digest=m["digest"],
    preflight=(d/"preflight.bin").read_bytes())
assert r["router_history_header_checked"]
assert r["terminal_observation"].get("physical_release_verified",False) is False
if d.name!="empty":
    assert r["terminal_observation"]["adopted"]
assert r["budget"]["ticks"]==2004 and r["budget"]["hardware_clearance"] is False
print(json.dumps({"source":r["mcu_source"],"first_refusal":r["budget"]["first_refusal"],
                  **({"slot":r["slot_drain"]} if "slot_drain" in r else {})}))
"""


# Expected page counts include terminal but exclude the initial binding.
SLOT_CASES = {
    "normal": (117, 17, "collected"),
    "loss": (120, 17, "collected"),
    "rewrite": (119, 16, "incomplete"),
    "generation": (120, 17, "incomplete"),
    "overflow": (119, 16, "incomplete"),
    "later": (103, 0, "no_unambiguous_adoption"),
    "empty": (103, 0, "no_snapshot"),
}


def check_slot(case, slot):
    _, pages, status = SLOT_CASES[case]
    require(
        slot.get("hardware_clearance") is False
        and (slot["pages"], slot["status"]) == (pages, status),
        "slot capture",
    )
    if status != "collected":
        require("detail" not in slot, "partial command evidence")
        return
    detail = slot["detail"]
    (jump,) = detail["jumps"]
    require(
        (jump["tick"], jump["selected"], jump["skipped"], jump["finding"])
        == (5003, 25, 24, "overwritten_in_jump_batch"),
        "unexpected overwrite",
    )
    require(
        detail["incident_overlap"] == []
        and detail["budget_overlap"] == ([5000] if case == "normal" else [5000, 5001]),
        "wrong tick coverage",
    )


def exercise(
    trial,
    candidate,
    binding,
    base,
    archive,
    output,
    *,
    with_slot=False,
    bricks_0131=None,
):
    from test_m2_startup_query import compile_probe

    mode = "slot" if with_slot else "first"
    missing = "m2_slot_match.py" if with_slot else "m2_first_reader.py"
    output.mkdir()
    with tempfile.TemporaryDirectory() as temp:
        root = Path(temp).resolve()
        before, after, inventory = bundle.assemble(
            trial, candidate, binding, base, root, segments=True, with_stages=mode
        )
        before, after = bundle.complete_baseline(
            before, after, inventory, archive, segments=True, with_stages=mode
        )
        packed = root / "packed"
        packed.mkdir()
        expected = {}
        for key, value in after.items():
            if key.startswith("python/") and before.get(key) != value:
                name = key[7:]
                require(
                    Path(name).name == name and name.endswith(".py"),
                    "unexpected host file",
                )
                (packed / name).write_bytes(value)
                expected[name] = sha(value)
        probe = root / "probe"
        probe.mkdir()
        exe = compile_probe(probe, mode)
        results = {}
        cases = tuple(SLOT_CASES) if with_slot else ("normal", "loss")
        faults = {"changed": "unstable J2"}
        if bricks_0131 is not None:
            require(with_slot, "C3 framework comparison requires --with-slot")
            faults.update(
                stop="stop brick",
                voice="close voice",
                peripheral="peripheral exception",
                timeout="brick timeout",
            )
        for case in (*cases, *faults, "missing"):
            if case == "missing":
                # Only the disposable build tree is modified, after both re-reads.
                (packed / missing).rename(root / "omitted.py")
            dest = output / case
            dest.mkdir()
            result = subprocess.run(
                [
                    sys.executable,
                    "-I",
                    "-B",
                    "-c",
                    CHILD,
                    packed,
                    Path(__file__).resolve().parent,
                    exe,
                    dest.resolve(),
                    case,
                    mode,
                    str(bricks_0131.resolve()) if bricks_0131 is not None else "",
                    faults.get(case, ""),
                ],
                cwd=root,
                check=False,
                input=json.dumps(expected),
                text=True,
                capture_output=True,
                timeout=35,
            )
            (dest / "stdout.log").write_text(result.stdout)
            (dest / "stderr.log").write_text(result.stderr)
            if case == "missing":
                require(
                    result.returncode != 0
                    and f"RuntimeError: unpacked module {missing}" in result.stderr,
                    "module fallback not detected",
                )
                results[case] = "rejected"
                continue
            result.check_returncode()
            (modules,) = [
                json.loads(row[7:])
                for row in result.stdout.splitlines()
                if row.startswith("packed=")
            ]
            require(
                (dest / "receipt.zip").exists() == (case not in faults),
                "publication mismatch",
            )
            rows = [
                json.loads(r) for r in result.stdout.splitlines() if r.startswith("{")
            ]
            calls = [(r["fault"], r["pages"], r["receipt"]) for r in rows]
            if case in faults and case != "changed":
                target = [(faults[case], SLOT_CASES["loss"][0], False)]
            elif case == "changed":
                target = [("unstable J2", 100 if with_slot else 121, False)]
            else:
                pages = (
                    SLOT_CASES[case][0]
                    if with_slot
                    else (124 if case == "loss" else 121)
                )
                target = [("", pages, True), ("startup", 0, False)]
            require(calls == target, "capture coverage")
            results[case] = {"modules": modules, "calls": calls}
            if case not in faults:
                report = json.loads(
                    subprocess.check_output(
                        [
                            sys.executable,
                            "-I",
                            "-B",
                            "-S",
                            "-c",
                            REVIEW,
                            packed,
                            dest.resolve(),
                        ],
                        cwd=root,
                        timeout=15,
                    )
                )
                require(
                    report["source"] == bundle.source_id(True, mode).decode(),
                    "wrong source",
                )
                require(
                    (report["first_refusal"]["seq"], report["first_refusal"]["status"])
                    == (
                        (5001, "same_tick")
                        if case != "normal"
                        else (None, "no_refusal")
                    ),
                    "wrong refusal",
                )
                if with_slot:
                    check_slot(case, report["slot"])
                results[case]["review"] = report
        result = {"host": expected, "cases": results, "hardware_clearance": False}
        if bricks_0131 is not None:
            from verify_m2_app import BRICKS_0131

            result["app_sources"] = BRICKS_0131
        return result


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    for key in ("trial", "candidate", "binding", "base", "archive", "output"):
        p.add_argument(key, type=Path)
    p.add_argument("--with-slot", action="store_true")
    p.add_argument(
        "--bricks-0131", type=Path, help="local pinned framework source directory"
    )
    print(json.dumps(exercise(**vars(p.parse_args())), indent=2))
