"""Read three offline grayscale PNG takes and a single exposure manifest."""
import argparse
import hashlib
import json
from pathlib import Path

import cv2
import numpy as np

if __package__:
    from . import m2_marker_edges as edges, m2_optical_reference as ref
else:
    import m2_marker_edges as edges, m2_optical_reference as ref

TAKES = ("rigid", "known", "trial")
require = ref.require


def unique(pairs):
    obj = dict(pairs)
    require(len(obj) == len(pairs), "duplicate manifest key")
    return obj


def review(root):
    """Unknown on inconsistent inputs. Digest matches check integrity, not provenance."""
    result = {"hardware_clearance": False, "status": "unknown", "takes": {}}
    try:
        raw = (root / "manifest.json").read_bytes()
        result["manifest_sha256"] = hashlib.sha256(raw).hexdigest()
        data = json.loads(raw, object_pairs_hook=unique)
        plan = data["plan"]
        require(type(plan) is dict, "invalid plan")
        n = plan["frames"]
        require(type(n) is int and n >= 3, "frame count")
        require(data["source"] in ("synthetic", "camera"), "source")
        result["source"] = data["source"]
        require(data["time_basis"] == "exposure_midpoint", "exposure timestamps required")
        require(set(data) == {"source", "time_basis", "plan", *TAKES}, "manifest fields")
        shape = None
        seen = set()
        inputs = {"plan": plan}
        for name in TAKES:
            folder = root / name
            take = data[name]
            keys = {"take", "setup", "ids", "seq", "mid_s", "sha256"}
            if name != "trial":
                keys.add("truth_deg")
            require(type(take) is dict and set(take) == keys, f"{name}: metadata fields")
            for field in ("mid_s", "truth_deg") if name != "trial" else ("mid_s",):
                rows = take[field]
                require(type(rows) is list and len(rows) == n and
                        all(type(row) is list and len(row) == 3 and
                            all(type(v) in (int, float) and np.isfinite(float(v)) for v in row)
                            for row in rows), f"{name}: {field}")
            hashes = take.pop("sha256")
            require(type(hashes) is list and len(hashes) == n, f"{name}: hashes")
            require(take["seq"] == list(range(n)) and all(type(i) is int for i in take["seq"]),
                    f"{name}: sequence")
            require(not folder.is_symlink() and
                    {p.name for p in folder.iterdir()} == {f"{i:06}.png" for i in range(n)},
                    f"{name}: missing or extra files")

            def frames():
                nonlocal shape
                for i, digest in enumerate(hashes):
                    path = folder / f"{i:06}.png"
                    require(not path.is_symlink() and path.is_file(), f"{name}/{i}: file type")
                    blob = path.read_bytes()
                    require(hashlib.sha256(blob).hexdigest() == digest, f"{name}/{i}: digest")
                    require(blob.startswith(b"\x89PNG\r\n\x1a\n") and blob[24:26] == b"\x08\x00",
                            f"{name}/{i}: expected 8-bit gray PNG")
                    gray = cv2.imdecode(np.frombuffer(blob, np.uint8), cv2.IMREAD_UNCHANGED)
                    require(gray is not None and gray.ndim == 2, f"{name}/{i}: decode")
                    if shape is None:
                        shape = gray.shape
                    require(shape == gray.shape, f"{name}/{i}: geometry")
                    key = hashlib.sha256(gray.tobytes()).digest()
                    require(key not in seen, f"{name}/{i}: repeated pixels, independence unknown")
                    seen.add(key)
                    yield i, gray

            inputs[name] = edges.recording(take, frames())
            points = np.array(inputs[name]["corners"])
            lengths = np.linalg.norm(points - np.roll(points, 1, axis=2), axis=3)
            result["takes"][name] = {"frames": n, "min_side_px": lengths.min(axis=(0, 2)).tolist()}
        result.update(ref.evaluate(inputs))
    except (KeyError, TypeError, OSError, ValueError, OverflowError, cv2.error) as exc:
        result["reason"] = str(exc)
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    report = review(parser.parse_args().root)
    print(json.dumps(report, ensure_ascii=False, allow_nan=False, indent=2))
    raise SystemExit(0 if report["status"] == "resolved" else 1)
