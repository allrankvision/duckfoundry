"""Cross-archive passive displacement baselines. No commands or support estimates."""

import json

import numpy as np
from m2_release_transfer import AXES, TIMES, require, windows


def predict(train, start):
    """Fit each axis at each acquisition from only that axis's initial encoder."""
    x = np.asarray([r["start"] for r in train], float)
    y = np.asarray([r["delta"] for r in train], float)
    q = np.asarray(start, float)
    require(
        x.shape == (len(train), len(AXES))
        and q.shape == (len(AXES),)
        and y.shape == (len(train), len(TIMES), len(AXES))
        and np.isfinite(x).all()
        and np.isfinite(y).all()
        and np.isfinite(q).all(),
        "invalid reference",
    )
    centered = x - x.mean(axis=0)
    norm = np.sum(centered**2, axis=0)
    require((norm > 0).all(), "constant initial coordinate")
    slope = np.sum(centered[:, None, :] * y, axis=0) / norm
    return y.mean(axis=0) + (q - x.mean(axis=0)) * slope


def compare(train, held):
    require(
        train
        and held
        and not ({r["name"] for r in train} & {r["name"] for r in held})
        and all(r["excluded"] is None for r in train + held),
        "split or invalid observation",
    )
    x = np.asarray([r["start"] for r in train])
    for row in held:
        q = np.asarray(row["start"])
        fits = predict(train, q)
        delta = np.asarray(row["delta"])
        require(delta.shape == fits.shape, "held shape")
        # Alignment is by sample number. Never use the held response to shift predictions.
        yield {
            "name": row["name"],
            "seq": row["seq"],
            "archive": row["archive"],
            "outside": ((q < x.min(axis=0)) | (q > x.max(axis=0))).tolist(),
            "linear": np.sqrt(np.mean((delta - fits) ** 2, axis=0)).tolist(),
            "static": np.sqrt(np.mean(delta**2, axis=0)).tolist(),
            "endpoint": (fits[-1] - delta[-1]).tolist(),
            "hardware_clearance": False,
        }


def folds(history):
    rows = [r for r in history if not r["excluded"]]
    for key in ("archive", "name"):
        for group in sorted({r[key] for r in rows}):
            train = [r for r in rows if r[key] != group]
            held = [r for r in rows if r[key] == group]
            for record in compare(train, held):
                yield dict(split=key, **record)


if __name__ == "__main__":
    for result in folds(windows()):
        print(json.dumps(result, allow_nan=False))
