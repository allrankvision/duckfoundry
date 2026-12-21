"""Offline only. Reconstruct stock sketch bytes and rehearse file transitions in memory.

No device, extraction, deployment or authorization. Missing local names never
prove absence on a board. The pinned references identify this specific trial.
"""

import argparse
import hashlib
import io
import json
import tarfile
from pathlib import Path

if __package__:
    from .m2_stock_status import inspect_status
else:
    from m2_stock_status import inspect_status

TRANSACTION = "ceb146c79451dd19ca7918d5044e7d395af47703df6e87aa01c8710520ab6f37"
ORIGINAL = "a516d6b99a1a443f672707f778430264d164ae527b12331d67a9bba8ec335877"
CANDIDATE = "d5c9b8ff4af8c46b257361f2ea8d18571f3ca9fc3c9be4bfc8e7342ae394a48a"
IMAGE = "162d4e6a90c6eed0df3fa8b2424a6fcd4d5f836c06dfd0338eb217f665400543"
SEGMENT_TREE = "a3f430eb29c1fa990db9886e6749dce1897aa01aa3328c51454353537aa606ed"
SEGMENT_IMAGE = "29d0382ed26cee80606c96c77edd56b609802b6fd75d0985c3f6503746bb2910"
SLOT_TREE = "d3dfcbc7315f51dccadda382e983dc534b143d690493395f0a3232698a0b3715"
SLOT_IMAGE = "77eea94181a8479cb4c7fea469fae63da95efc47e539468b9176783ff0d9182c"
FIRST_TREE = "259839e019453471add94da53ff3c04388a1732f71e5bfb39c3226fc989cfe1f"
FIRST_IMAGE = "7cc333f5a6e7abae1b505ff90176998098b5f381c4ea82510557b85b83598a4a"
BUDGET_TREE = "7929988319194e864e0049f9233ac82e109c5213abe08379ff3ee1b3ba59c9c0"
BUDGET_IMAGE = "33c9a0ae186e257fb6a634f983eee1a40e2f6f5993c5f42a2c27f704e0324985"
RX_TREE = "5163e0b1228ed1213c9820eaee3f1cf721384617432ff32a150a88f0965b888e"
RX_IMAGE = "d591fc90503c22719f5d1597c72021f5fcfd8d23b06a4807e0c38472cb72972d"
QUERY_TREE = "c0b22e370de5161beefaadfb3b24541933c58fc4d734de4991b2d17c24e3ddbe"
QUERY_IMAGE = "292f5f4c596203994598ba9373d1b56d9087062b5c14c3ba982620c01edd51ca"
LINK_TREE = "3d5dd4598536a2625c54d4ed554400e4075971642751d52c1468c8dd663c9b44"
LINK_IMAGE = "edcb82ffaaf98db29f607d783028a05eec6ed5240aa2d03dc8f7e4a8932424c2"
REFUSAL_TREE = "930013d23528072333e5f4beb2c343219ebc37fcb233a44aa52bdb6f87653019"
REFUSAL_IMAGE = "d63e1598747d31cff46dea2a509dd8c5d28e4294fbdc1998dc100bb1690e8d0e"
STAGE_TREE = "8de1264759578afe48e3954f1b49497ee175d1e347cda1201fb5de0689180b14"
STAGE_IMAGE = "bdb3179db9c07d72b335d08a49123da509f056aa7cfc322eae7f2be2fd228f95"
META = ".cache/xgoduck-stm32.json"
FW = ".cache/sketch.fw"


def require(ok, message):
    if not ok:
        raise ValueError(message)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def tree(root, pin):
    require(root.is_dir() and not root.is_symlink(), "invalid sketch root")
    files = {}
    for p in root.rglob("*"):
        require(not p.is_symlink(), "linked sketch entry")
        if p.is_dir():
            continue
        require(p.is_file(), "non-file sketch entry")
        files["sketch/" + p.relative_to(root).as_posix()] = p.read_bytes()
    index = {k: sha(v) for k, v in files.items()}
    require(
        sha(json.dumps(index, sort_keys=True, separators=(",", ":")).encode()) == pin,
        "unrecognized sketch contents",
    )
    return files


def backup(blob, expected):
    files = {}
    with tarfile.open(fileobj=io.BytesIO(blob), mode="r:gz") as archive:
        for item in archive:
            key = item.name.removeprefix("./")
            require(
                item.isreg()
                and key in expected
                and key not in files
                and item.size <= 8_000_000,
                "unexpected backup entry",
            )
            data = archive.extractfile(item).read()
            require(sha(data) == expected[key], "backup mismatch")
            files[key] = data
    require(files.keys() == expected.keys(), "incomplete backup")
    return files


def recovery_order(before, after, state):
    """Plan only. Never overwrite any unrecognized content or treat loss as addition."""
    require(
        before.keys() <= after.keys() and before.keys() <= state.keys() <= after.keys(),
        "unknown inventory",
    )
    for key, actual in state.items():
        require(
            isinstance(actual, bytes)
            and (actual == before.get(key) or actual == after[key]),
            "foreign content",
        )
    return [k for k in sorted(state, reverse=True) if state[k] != before.get(k)]


def apply_prefix(before, state, order, n):
    result = state.copy()
    for key in order[:n]:
        if key in before:
            result[key] = before[key]
        else:
            del result[key]
    return result


def rehearse(before, after):
    changes = sorted(k for k, v in after.items() if before.get(k) != v)
    state = before.copy()
    cases = 0
    for n in range(len(changes) + 1):
        if n:
            k = changes[n - 1]
            state[k] = after[k]
        order = recovery_order(before, after, state)
        require(len(order) == n, "lost change")
        for stop in range(n + 1):
            partial = apply_prefix(before, state, order, stop)
            retry = recovery_order(before, after, partial)
            require(
                apply_prefix(before, partial, retry, len(retry)) == before,
                "incomplete recovery",
            )
            cases += 1
    return cases


def unpack_image(blob):
    result = {}
    with tarfile.open(fileobj=io.BytesIO(blob), mode="r:gz") as archive:
        for item in archive:
            if item.isdir():
                continue
            require(
                item.isreg() and item.name not in result and item.size <= 8_000_000,
                "bad image entry",
            )
            result[item.name] = sha(archive.extractfile(item).read())
    target = result.pop("sketch.fw/build.path/sketch.ino.elf-zsk.bin")
    require(len(result) == 3, "unexpected image payload")
    return target, result


def inventory(before, inputs, added):
    expected = before.copy()
    for k, digest in inputs.items():
        require(
            k not in expected or expected[k] == digest, "conflicting original digest"
        )
        expected[k] = digest
    require(not set(added).intersection(expected), "candidate collides with original")
    return {"regular": expected, "absent": sorted(added)}


def check_inventory(expected, observed):
    """Missing, inaccessible and confirmed absent are different observations."""
    regular = expected["regular"]
    absent = set(expected["absent"])
    require(set(observed) == set(regular) | absent, "missing or extra path")
    for name, digest in regular.items():
        entry = observed[name]
        require(
            type(entry) is dict
            and entry.get("kind") == "regular"
            and entry.get("sha256") == digest
            and entry.get("links") == 1
            and type(entry.get("links")) is int
            and entry.get("parents_verified") is True,
            "stock path mismatch " + name,
        )
    for name in absent:
        require(
            observed[name] == {"kind": "absent", "parents_verified": True}
            and observed[name]["parents_verified"] is True,
            "absence unconfirmed " + name,
        )


def candidate_pins(segments, with_stages):
    require(
        type(segments) is bool
        and (
            type(with_stages) is bool
            or (
                type(with_stages) is str and with_stages in ("refusal", "link", "query", "rx", "budget", "first", "slot")
            )
        )
        and (not with_stages or segments),
        "incompatible variants",
    )
    if with_stages == "slot":
        return SLOT_TREE, SLOT_IMAGE
    if with_stages == "first":
        return FIRST_TREE, FIRST_IMAGE
    if with_stages == "budget":
        return BUDGET_TREE, BUDGET_IMAGE
    if with_stages == "rx":
        return RX_TREE, RX_IMAGE
    if with_stages == "query":
        return QUERY_TREE, QUERY_IMAGE
    if with_stages == "link":
        return LINK_TREE, LINK_IMAGE
    if with_stages == "refusal":
        return REFUSAL_TREE, REFUSAL_IMAGE
    if with_stages:
        return STAGE_TREE, STAGE_IMAGE
    return (SEGMENT_TREE, SEGMENT_IMAGE) if segments else (CANDIDATE, IMAGE)


def audit(trial, candidate, binding, *, segments=False, with_stages=False):
    raw = (trial / "transaction.json").read_bytes()
    require(sha(raw) == TRANSACTION, "wrong rt02 transaction")
    tx = json.loads(raw)
    require(
        json.loads(binding.read_bytes())["files"] == tx["before"],
        "different archived stock inventory",
    )
    archive = (trial / "release.tar.gz").read_bytes()
    require(sha(archive) == tx["backup"], "wrong release archive")
    saved = backup(archive, tx["before"])
    meta = json.loads(saved[META])
    require(meta["firmware_sha256"] == sha(saved[FW]), "stock image mismatch")
    patch = backup(
        (trial / "bench-files.tar.gz").read_bytes(),
        {k: tx["after"][k] for k in tx["names"]},
    )
    original, platform = unpack_image(saved[FW])
    previous, prior_platform = unpack_image(patch[FW])
    require(
        original != previous
        and platform == prior_platform
        and "rt02-" + previous == tx["identity"],
        "historical image identity",
    )
    require(
        json.loads((trial / "identity.json").read_bytes())["program"] == tx["identity"],
        "host identity",
    )
    earlier = tree(trial / "sketch", ORIGINAL)
    stock = {}
    for k, v in meta["inputs"].items():
        if not k.startswith("sketch/"):
            continue
        data = saved.get(k, earlier.get(k))
        require(data is not None and sha(data) == v, "missing original input " + k)
        stock[k] = data
    require(stock.keys() == earlier.keys(), "incomplete source scope")
    tree_pin, image_pin = candidate_pins(segments, with_stages)
    current = tree(candidate / "sketch", tree_pin)
    image = sha((candidate / "build/sketch.ino.elf-zsk.bin").read_bytes())
    require(image == image_pin, "candidate binary changed")
    changed = sorted(k for k in stock if current.get(k) != stock[k])
    added = sorted(current.keys() - stock.keys())
    deployment = json.loads((trial / "deployment.json").read_bytes())
    require(
        all(
            deployment.get(k) is True
            for k in ("observed", "unloaded", "restored", "health_ok")
        )
        and deployment["rollback_issues"] == [],
        "historical recovery issue",
    )
    status = inspect_status(json.loads((trial / "restored.json").read_bytes()))
    require(not status["blockers"], "historical idle check failed")
    post = json.loads((trial / "post.json").read_bytes())["result"]
    require(
        post["blockers"] == [] and post["alarms"] == 0 and post["complete_delta"] > 0,
        "historical postflight issue",
    )
    return {
        "historical_image_sha256": original,
        "historical_patch_cases": rehearse(saved, saved | patch),
        "historical_backup_count": len(saved),
        "stock_sources": len(stock),
        "candidate_sources": len(current),
        "changed": changed,
        "added": added,
        "not_in_previous_write_list": sorted(set(changed + added) - set(tx["names"])),
        "reconstructed_outside_backup": sorted(set(changed) - set(saved)),
        "source_interruption_cases": rehearse(stock, current),
        "image_sha256": image,
        "matches_prior_build": image == IMAGE,
        "historical_postflight": {
            "range_v": status["voltage_range_v"],
            "complete_delta": post["complete_delta"],
            "missed_delta": post["missed_delta"],
        },
        "expected_inventory": inventory(tx["before"], meta["inputs"], added),
        "requires_live_inventory": True,
        "hardware_clearance": False,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for k in ("trial", "candidate", "binding"):
        parser.add_argument(k, type=Path)
    args = parser.parse_args()
    print(json.dumps(audit(args.trial, args.candidate, args.binding), indent=2))
