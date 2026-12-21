"""Analytic textures, no footage or application imports."""

import unittest

import m2_head_video as video
import numpy as np


class ArchivedMotion(unittest.TestCase):
    def setUp(self):
        self.t = np.arange(360) / 30
        self.signal = 0.22 * np.sin(10 * np.pi * self.t)

    def test_patch_translation_and_offset(self):
        y, x = np.indices((48, 58), dtype=float)
        frames = []
        for d in self.signal[:30]:
            frames.append(
                120
                + 40 * np.sin((x - d) * 0.18)
                + 20 * np.cos((y + 2 * d) * 0.2)
                + 30 * d
            )
        xy = video.track(np.array(frames), 0)
        np.testing.assert_allclose(xy[:, 0], self.signal[:30], atol=0.006)
        np.testing.assert_allclose(xy[:, 1], -2 * self.signal[:30], atol=0.006)

    def test_single_edge_does_not_resolve_motion(self):
        with self.assertRaisesRegex(ValueError, "unobservable"):
            video.track(np.tile(np.arange(32), (6, 32, 1)), 0)

    def test_rigid_and_brightness(self):
        xy = np.zeros((360, 9, 2))
        xy[:, :, 0] = self.signal[:, None]
        self.assertFalse(any(r["selected"] for r in video.summarize(self.t, xy)))
        xy[:, :3, 0] += self.signal[:, None]
        for record in video.summarize(self.t, xy):
            self.assertTrue(record["selected"])
            np.testing.assert_allclose(record["dominant_hz"], 5)
        xy[:, 7, 0] -= self.signal
        self.assertFalse(any(r["selected"] for r in video.summarize(self.t, xy)))

    def test_disagreement(self):
        xy = np.zeros((360, 9, 2))
        xy[:, :3, 0] = self.signal[:, None]
        xy[:, 2, 0] *= -1
        self.assertFalse(any(r["selected"] for r in video.summarize(self.t, xy)))

    def test_gap(self):
        self.t[300:] += 0.034
        with self.assertRaisesRegex(ValueError, "presentation"):
            video.summarize(self.t, np.zeros((360, 9, 2)))

    def test_aliased_pair(self):
        # This recording cannot identify 5 vs 25 Hz with 30 fps samples.
        np.testing.assert_allclose(
            self.signal, -0.22 * np.sin(50 * np.pi * self.t), atol=2e-13
        )
