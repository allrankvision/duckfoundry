"""Historical image-plane diagnostic. No physical angle or exposure sync."""

import argparse
import hashlib
import json
from pathlib import Path

import m2_head_video as video
import numpy as np

# Central 360 frames of each torso match >0.90. No head-motion selection.
RUNS = {
    "yaw01": (
        "c79431399215385dd0bea496aa3d1237090c34e9b1206c805df73b13a30c1a18",
        (2515,),
    ),
    "yaw02": (
        "a57eb9643941f08e67e2e76a120d7ea4548aaae6dda53359b2bc7e81fe0d115f",
        (2697, 3889, 5104),
    ),
}
CENTERS = np.array([[(x + r - 1) / 2, (y + b - 1) / 2] for x, y, r, b in video.BOXES])


def rigidity(offsets):
    """Necessary condition for a planar rigid transform of five patch centers.

    Per point Euclidean error e (including reference localization) permits
    distance error up to 2e per frame, hence a range up to 4e across a window.
    No assumption that an actual textured patch is a point or e is known.
    """
    a = np.asarray(offsets, dtype=float)
    video.require(a.shape == (30, 9, 2) and np.isfinite(a).all(), "invalid tracks")
    points = CENTERS[:5] + a[:, :5]
    i, j = np.triu_indices(5, 1)
    spread = np.ptp(np.linalg.norm(points[:, i] - points[:, j], axis=2), axis=0)
    cross = (i < 3) & (j >= 3)
    return {
        "head_body_px": float(spread[cross].max()),
        "head_only_px": float(spread[j < 3].max()),
        "body_only_px": float(spread[i >= 3].max()),
        "cross_error_floor_px": float(spread[cross].max() / 4),
    }


def analyze(t, xy):
    rows = video.summarize(t, xy)
    for row in rows:
        k = row["first"]
        row.update(rigidity(xy[k : k + 30]))
    return rows


def archive(root, name):
    import av

    pin, starts = RUNS[name]
    path = root / name / "video.mp4"
    video.require(hashlib.sha256(path.read_bytes()).hexdigest() == pin, "wrong clip")
    with av.open(str(path)) as container:
        frames = enumerate(container.decode(video=0))
        for first in starts:
            times = []
            boxes = [[] for _ in video.BOXES]
            for i, frame in frames:
                if i < first:
                    continue
                image = frame.to_ndarray(format="gray")
                video.require(image.shape == (720, 1280), "wrong geometry")
                times.append(float(frame.time))
                for data, (x, y, r, b) in zip(boxes, video.BOXES, strict=True):
                    data.append(image[y:b, x:r].copy())
                if len(times) == 360:
                    break
            video.require(len(times) == 360, "short clip")
            refs = {}
            for ref in (180, 90, 270):
                try:
                    xy = np.stack([video.track(s, ref) for s in boxes], axis=1)
                except ValueError as error:
                    refs[str(ref)] = {"unavailable": str(error)}
                    continue
                refs[str(ref)] = {"windows": analyze(np.array(times), xy)}
            # Secondary sensitivity check. No displacement comparison across
            # local references. Keep unavailable windows in their original slots.
            local = []
            for start in range(0, 360, 30):
                try:
                    sub = np.stack(
                        [video.track(s[start : start + 30], 15) for s in boxes], axis=1
                    )
                except ValueError as error:
                    local.append({"first": start, "unavailable": str(error)})
                    continue
                row = video.window(np.array(times[start : start + 30]), sub, start)
                row.update(rigidity(sub))
                local.append(row)
            yield {
                "local": local,
                "name": name,
                "first": first,
                "refs": refs,
                "physical_angle_verified": False,
            }


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("archive", type=Path)
    root = parser.parse_args().archive
    print(
        json.dumps(
            [row for name in RUNS for row in archive(root, name)], allow_nan=False
        )
    )
