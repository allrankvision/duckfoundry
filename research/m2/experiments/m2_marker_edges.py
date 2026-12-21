"""Offline three-marker yaw input. No camera, motion or timing inference.

Requires undistorted, grayscale, dark-on-light square markers with clear
borders. A fitted edge is not an error bound. Supply independent metrology,
control takes and exposure timestamps to m2_optical_reference.evaluate.
"""
import cv2
import numpy as np

if __package__:
    from .m2_optical_reference import require
else:
    from m2_optical_reference import require


def detector():
    params = cv2.aruco.DetectorParameters()
    params.cornerRefinementMethod = cv2.aruco.CORNER_REFINE_SUBPIX
    params.minMarkerPerimeterRate = 0.018
    return cv2.aruco.ArucoDetector(
        cv2.aruco.getPredefinedDictionary(cv2.aruco.DICT_4X4_50), params
    )


def border(gray, a, b):
    # Scan along the coordinate most nearly normal to this edge. Integrate
    # brightness across the transition instead of picking the darkest pixel.
    reverse = abs(b[1] - a[1]) > abs(b[0] - a[0])
    if reverse:
        gray, a, b = gray.T, a[::-1], b[::-1]
    x0, x1 = sorted((a[0], b[0]))
    span = x1 - x0
    require(span >= 64, "short edge")
    x = np.arange(np.ceil(x0 + span * .12), x1 - span * .12, dtype=int)
    mid = np.rint(a[1] + (x - a[0]) * (b[1] - a[1]) / (b[0] - a[0])).astype(int)
    require(x.min() >= 0 and x.max() < gray.shape[1] and
            mid.min() >= 6 and mid.max() + 6 < gray.shape[0], "clipped edge")
    strip = gray[mid[:, None] + np.arange(-6, 7), x[:, None]].astype(float)
    left, right = strip[:, :2].mean(axis=1), strip[:, -2:].mean(axis=1)
    sign = np.sign(b[0] - a[0]) * (-1 if reverse else 1)
    require(((left - right) * sign > 60).all(), "edge contrast")
    y = mid - 6.5 + (strip.sum(axis=1) - 13 * right) / (left - right)
    dx = x - x.mean()
    slope = dx @ y / (dx @ dx)
    intercept = y.mean() - slope * x.mean()
    require(np.max(abs(y - slope * x - intercept)) <= .45, "broken edge")
    return [1, -slope, intercept] if reverse else [-slope, 1, intercept]


def extract(gray, reader):
    require(gray.ndim == 2 and gray.dtype == np.uint8, "expected grayscale uint8")
    boxes, ids, _ = reader.detectMarkers(gray)
    require(ids is not None and sorted(ids.ravel().tolist()) == [0, 1, 2],
            "missing, extra or duplicate marker")
    initial = np.asarray(boxes, dtype=float)[ids.ravel().argsort()].reshape(3, 4, 2)
    fitted = np.empty_like(initial)
    for j, box in enumerate(initial):
        lines = np.array([border(gray, box[i], box[(i+1) % 4]) for i in range(4)])
        for i in range(4):
            pair = lines[[i-1, i]]
            require(abs(np.linalg.det(pair[:, :2])) > .5, "parallel edges")
            fitted[j, i] = np.linalg.solve(pair[:, :2], pair[:, 2])
    require(np.linalg.norm(fitted - initial, axis=2).max() <= 2, "unstable intersection")
    return initial, fitted


def recording(metadata, frames):
    """Keep caller-provided exposure rows in order. Reject the entire take on loss."""
    require("corners" not in metadata, "already measured")
    reader = detector()
    collected = []
    shape = None
    for expected, (seq, image) in zip(metadata["seq"], frames, strict=True):
        require(type(seq) is int and expected == seq == len(collected), "frame mismatch")
        if shape is None:
            shape = image.shape
        require(image.shape == shape, "geometry changed")
        _, points = extract(image, reader)
        collected.append(points.tolist())
    require(len(collected) == len(metadata["mid_s"]) > 0, "missing exposure")
    return dict(metadata, corners=collected)
