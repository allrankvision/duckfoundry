"""Image-plane fixtures, no camera or device."""
import unittest

import cv2
import numpy as np

import m2_marker_edges as edges

DICT = cv2.aruco.getPredefinedDictionary(cv2.aruco.DICT_4X4_50)


def render(degrees, side=192, ids=(0, 1, 2), phase=.15, scale=8, common=False):
    # Supersampled binary raster. Coordinates refer to pixel centers.
    n = side + 112
    tiles, truth = [], []
    for i, (angle, code) in enumerate(zip(degrees, ids, strict=True)):
        mark = cv2.aruco.generateImageMarker(DICT, code, 60)
        center = np.array([n/2 + phase + .31*i, n/2 - .23*i])
        if i == 1:
            center[0] -= phase
        if i == 2 and common:
            # Rotate the head center around the body center as well.
            lever = np.array([2*n + .62, -.46])
            center += cv2.getRotationMatrix2D((0, 0), angle, 1)[:, :2] @ lever - lever
        transform = cv2.getRotationMatrix2D((0, 0), angle, side / 60)
        transform[:, 2] = center - transform[:, :2] @ [29.5, 29.5]
        points = np.array([[0, 0], [60, 0], [60, 60], [0, 60]]) - .5
        truth.append(points @ transform[:, :2].T + transform[:, 2] + [n*i, 0])
        transform *= scale
        transform[:, 2] += (scale-1)/2
        high = cv2.warpAffine(mark, transform, (n*scale, n*scale),
                              flags=cv2.INTER_NEAREST, borderValue=255)
        tiles.append(cv2.resize(high, (n, n), interpolation=cv2.INTER_AREA))
    return cv2.GaussianBlur(np.hstack(tiles), (7, 7), .9), np.array(truth)


class Markers(unittest.TestCase):
    def test_orientation_and_ids(self):
        for angles in ([0., .22, -.22], [90., -90., 180.], [17., -24., 32.]):
            image, actual = render(angles)
            _, fitted = edges.extract(image, edges.detector())
            self.assertLess(np.linalg.norm(fitted - actual, axis=2).max(), .13)

    def test_reject(self):
        for ids in [(0, 0, 2), (0, 1, 4)]:
            image, _ = render([0]*3, ids=ids)
            with self.assertRaises(ValueError):
                edges.extract(image, edges.detector())
        with self.assertRaises(ValueError):
            edges.extract(np.zeros((100, 200), np.uint8), edges.detector())
        image, _ = render([0]*3)
        with self.assertRaises(ValueError):
            edges.extract(image[:, 55:], edges.detector())
        with self.assertRaises(ValueError):
            edges.extract(image // 6, edges.detector())

    def test_sequence(self):
        image, _ = render([0]*3)
        meta = dict(seq=[0, 1], mid_s=[[0]*3, [.01]*3])
        for indices in ([0], [1, 0], [0, 0], [0, 1, 2]):
            with self.assertRaises(ValueError):
                edges.recording(meta, [(i, image) for i in indices])
        with self.assertRaisesRegex(ValueError, "geometry changed"):
            edges.recording(meta, enumerate([image, image[:-1]]))
        take = edges.recording(meta, enumerate([image, image]))
        self.assertEqual(np.shape(take["corners"]), (2, 3, 4, 2))
        self.assertNotIn("corners", meta)

    def test_pixels_to_relative_interval(self):
        from m2_optical_reference import evaluate

        data = {"plan": dict(setup="synthetic", qualified=True, frames=12,
                             speed_dps=10, timing_s=.00005, slip_deg=.001,
                             max_gap_s=.009, corner_px=.14)}
        t = np.arange(12) / 120
        for i, name in enumerate(("rigid", "known", "trial")):
            common = name == "rigid"
            yaw = .22 * np.cos(2*np.pi*6*t + i*.1)
            truth = np.column_stack((yaw*common, t*0, yaw))
            metadata = dict(take=name, setup="synthetic", ids=[0, 1, 2],
                            seq=list(range(12)), mid_s=np.tile(t[:, None], (1, 3)))
            if name != "trial":
                metadata["truth_deg"] = truth
            frames = [render(row, side=240, phase=.37*i+.1, common=common) for row in truth]
            take = edges.recording(metadata, enumerate(image for image, _ in frames))
            actual = np.array([corners for _, corners in frames])
            self.assertLessEqual(np.linalg.norm(take["corners"] - actual, axis=-1).max(), .14)
            data[name] = take
        result = evaluate(data)
        self.assertEqual(result["status"], "resolved")
        low, high = result["pairs"]["head_body"]["interval_deg"]
        self.assertTrue(low <= np.ptp(yaw) <= high)
