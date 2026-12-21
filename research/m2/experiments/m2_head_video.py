"""Archived image-plane displacement only. Not marker calibration or MCU sync.

Fixed boxes chosen on upright diag01. Apply unchanged to diag02. Coordinates
are pixels, right and down positive. Timestamps refer to presentation, not
exposure. No video frames are written to the report.
"""

import argparse
import hashlib
import json
from pathlib import Path

import numpy as np

CLIPS = {
    "diag01": (
        "fe3c3a5342b37f4ff46c373c5a77f045428c727d24187786faf4710ca501714b",
        2880,
    ),
    "diag02": (
        "442b2c3a7a992a157c4d483be40d5a013a051dbae7739b4099ff7e175bbd62bb",
        2660,
    ),
}
# center aperture, two bill corners, two trunk fastener clusters, two feet,
# two background patches. Never treat the feet as a ground reference.
BOXES = (
    (660, 8, 740, 75),
    (576, 66, 624, 123),
    (770, 65, 823, 122),
    (629, 355, 680, 413),
    (698, 354, 756, 414),
    (570, 470, 630, 549),
    (771, 482, 833, 554),
    (447, 306, 514, 401),
    (861, 320, 968, 400),
)


def require(ok, message):
    if not ok:
        raise ValueError(message)


def track(stack, ref):
    """Small shifts from symmetric spatial gradients and brightness offset."""
    a = np.asarray(stack, dtype=np.float64)
    require(
        a.ndim == 3 and min(a.shape[1:]) >= 12 and np.isfinite(a).all(), "invalid patch"
    )
    # Separable binomial smoothing. Do not wrap pixels across the boundary.
    for axis in (1, 2):
        a = np.moveaxis(a, axis, -1)
        a = (a[..., :-2] + 2 * a[..., 1:-1] + a[..., 2:]) / 4
        a = np.moveaxis(a, -1, axis)

    def center(x):
        x = x.reshape(len(x), -1)
        return x - x.mean(axis=1, keepdims=True)

    x = center((a[:, 1:-1, 2:] - a[:, 1:-1, :-2]) / 2)
    y = center((a[:, 2:, 1:-1] - a[:, :-2, 1:-1]) / 2)
    g = np.stack(((x + x[ref]) / 2, (y + y[ref]) / 2), axis=2)
    d = center(a[ref, 1:-1, 1:-1] - a[:, 1:-1, 1:-1])
    normal = np.einsum("nti,ntj->nij", g, g)
    ev = np.linalg.eigvalsh(normal)
    require(np.all(ev[:, 0] > 1e-5 * ev[:, 1]), "unobservable displacement")
    rhs = np.einsum("nti,nt->ni", g, d)
    out = np.linalg.solve(normal, rhs[..., None])[..., 0]
    require(np.max(abs(out)) < 2, "outside small-displacement regime")
    return out


def summarize(t, xy):
    require(
        t.shape == (360,) and xy.shape == (360, 9, 2) and np.isfinite(xy).all(),
        "invalid data",
    )
    dt = np.diff(t)
    require(np.all((dt > 0.032) & (dt < 0.035)), "nonuniform presentation")
    return [
        window(t[start : start + 30], xy[start : start + 30], start, np.mean(dt))
        for start in range(0, len(t), 30)
    ]


def window(t, xy, start, interval=None):
    require(
        t.shape == (30,) and xy.shape == (30, 9, 2) and np.isfinite(xy).all(),
        "invalid window",
    )
    dt = np.diff(t)
    require(np.all((dt > 0.032) & (dt < 0.035)), "nonuniform presentation")
    block = xy[:, :, 0]
    body = block[:, 3:5].mean(axis=1)
    relative = block - body[:, None]
    head = relative[:, :3]
    width = np.ptp(relative, axis=0)
    v = head - head.mean(axis=0)
    norm = np.linalg.norm(v, axis=0)
    corr = None
    if np.min(norm) > 1e-8:
        z = v / norm
        corr = float((z.T @ z)[np.triu_indices(3, 1)].min())
    # Exploratory screen, chosen after inspecting the recordings.
    # Reject common movement, including the initial settling interval.
    selected = bool(
        corr is not None
        and corr >= 0.8
        and width[:3].min() >= 0.20
        and width[5:].max() <= 0.15
    )
    # No interpolation between DFT bins. A peak alone need not be periodic.
    hz = np.fft.rfftfreq(30, np.mean(dt) if interval is None else interval)
    bins = np.argmax(abs(np.fft.rfft(v, axis=0))[1:], axis=0) + 1
    return {
        "dominant_hz": hz[bins].tolist() if selected else None,
        "first": start,
        "pts_s": [float(t[0]), float(t[-1])],
        "relative_pp_px": width.tolist(),
        "body_pp_px": float(np.ptp(body)),
        "min_r": corr,
        "selected": selected,
    }


def decode(path, name):
    import av

    digest, first = CLIPS[name]
    require(
        hashlib.sha256(path.read_bytes()).hexdigest() == digest, "different recording"
    )
    ts = []
    stacks = [[] for _ in BOXES]
    with av.open(str(path)) as container:
        for index, frame in enumerate(container.decode(video=0)):
            if index < first:
                continue
            if index >= first + 360:
                break
            ts.append(float(frame.time))
            im = frame.to_ndarray(format="gray")
            require(im.shape == (720, 1280), "changed geometry")
            for stack, (x, y, r, b) in zip(stacks, BOXES, strict=True):
                stack.append(im[y:b, x:r].copy())
    require(len(ts) == 360, "short clip")
    return np.array(ts), stacks


def report(root, name):
    t, patches = decode(root / name / "video.mp4", name)

    def series(ref):
        return np.stack([track(s, ref) for s in patches], axis=1)

    primary = series(180)
    blocks = summarize(t, primary)
    checks = []
    for ref in (90, 270):
        records = summarize(t, series(ref))
        checks.append([r["first"] for r in records if r["selected"]])
    return {
        "name": name,
        "first_frame": CLIPS[name][1],
        "blocks": blocks,
        "other_references": checks,
        "pts_s": t.tolist(),
        "offset_px": primary.tolist(),
        "physical_angle_verified": False,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    args = parser.parse_args()
    print(json.dumps([report(args.archive, name) for name in CLIPS], allow_nan=False))
