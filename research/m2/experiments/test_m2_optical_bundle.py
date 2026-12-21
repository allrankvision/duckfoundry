import hashlib
import json
import tempfile
import unittest
from pathlib import Path

import cv2
import numpy as np

import m2_optical_bundle as bundle
from test_m2_marker_edges import render


def fixture(root, common_trial=False):
    t = np.arange(12) / 120
    plan = dict(setup="synthetic bench", qualified=True, frames=len(t),
                speed_dps=10, timing_s=.00005, slip_deg=.001,
                max_gap_s=.009, corner_px=.14)
    data = dict(plan=plan, time_basis="exposure_midpoint", source="synthetic")
    for i, name in enumerate(bundle.TAKES):
        folder = root / name
        folder.mkdir()
        common = name == "rigid" or (name == "trial" and common_trial)
        yaw = .22 * np.cos(2*np.pi*6*t + i*.1)
        truth = np.column_stack((yaw*common, t*0, yaw))
        meta = dict(take=name, setup=plan["setup"], ids=[0, 1, 2],
                    seq=list(range(len(t))), mid_s=np.tile(t[:, None], (1, 3)).tolist(),
                    sha256=[])
        if name != "trial":
            meta["truth_deg"] = truth.tolist()
        for j, row in enumerate(truth):
            image, _ = render(row, side=240, phase=.37*i+.1+.02*j, common=common)
            ok, raw = cv2.imencode(".png", image)
            assert ok
            (folder / f"{j:06}.png").write_bytes(raw.tobytes())
            meta["sha256"].append(hashlib.sha256(raw).hexdigest())
        data[name] = meta
    (root / "manifest.json").write_text(json.dumps(data))
    return data


class Bundle(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.meta = fixture(self.root)

    def test_complete(self):
        result = bundle.review(self.root)
        self.assertFalse(result["hardware_clearance"])
        self.assertEqual(result["source"], "synthetic")
        self.assertEqual(result["status"], "resolved", result)
        low, high = result["pairs"]["head_body"]["interval_deg"]
        self.assertTrue(low < .44 < high)

    def test_replacements(self):
        trial = self.root / "trial"
        first = trial / "000000.png"
        second = trial / "000001.png"
        first.write_bytes(second.read_bytes())
        self.assertIn("digest", bundle.review(self.root)["reason"])
        hashes = self.meta["trial"]["sha256"]
        hashes[0] = hashes[1]
        (self.root / "manifest.json").write_text(json.dumps(self.meta))
        self.assertIn("repeated pixels", bundle.review(self.root)["reason"])
        first.unlink()
        self.assertIn("missing", bundle.review(self.root)["reason"])

    def test_manifest(self):
        path = self.root / "manifest.json"
        text = path.read_text()
        path.write_text('{"plan":null,' + text[1:])
        self.assertIn("duplicate", bundle.review(self.root)["reason"])
        for section, key, v in [
            ("plan", "qualified", False), ("trial", "truth_deg", []),
            ("trial", "ids", [0, 2, 1]), ("known", "take", "trial"),
            ("rigid", "seq", [0]*12), ("known", "setup", "other"),
            ("trial", "mid_s", [[0]*3]*12),
            ("trial", "mid_s", [[j/120, j/120, False] for j in range(12)]),
        ]:
            obj = json.loads(text)
            obj[section][key] = v
            path.write_text(json.dumps(obj))
            with self.subTest(section=section, key=key):
                self.assertEqual(bundle.review(self.root)["status"], "unknown")
        self.meta["time_basis"] = "delivery"
        path.write_text(json.dumps(self.meta))
        self.assertIn("exposure", bundle.review(self.root)["reason"])
