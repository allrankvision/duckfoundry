"""Seeded numerical corners, no camera or application dependencies."""

import unittest

import numpy as np

if __package__:
    from .m2_optical_reference import evaluate
else:
    from m2_optical_reference import evaluate


def fixture(width=160, grid=0, offset=0, rigid=False):
    n = 240
    plan = {
        "frames": n,
        "setup": "planar rig",
        "qualified": True,
        "speed_dps": 10,
        "max_gap_s": 0.009,
        "slip_deg": 0.001,
        "timing_s": 0.00005,
        "corner_px": grid / np.sqrt(2) if grid else 0.01,
    }
    data = {"plan": plan}
    t = np.arange(n) / 120
    template = np.array([-1 + 1j, 1 + 1j, 1 - 1j, -1 - 1j]) * width / 2
    rng = np.random.default_rng(412)
    for name, phase in [("rigid", 0.3), ("known", 1.1), ("trial", 0.0)]:
        # Different takes, common rotation or independent head movement.
        common = name == "rigid" or (name == "trial" and rigid)
        times = np.repeat(t[:, None], 3, axis=1)
        if name == "trial":
            times[:, 2] += offset

        def trajectory(x, phase=phase, common=common):
            swing = 0.22 * np.sin(2 * np.pi * 5 * x + phase)
            return swing * np.array([common, False, True])

        yaw = trajectory(times)
        rotation = np.exp(1j * np.deg2rad(yaw))
        centers = np.full((n, 3), 960 - 540j)
        centers[:, 1] -= 440
        centers[:, 2] += (440.48 - 0.48j) * (rotation[:, 2] if common else 1)
        z = centers[:, :, None] + rotation[:, :, None] * template
        xy = np.stack([z.real, -z.imag], axis=-1)
        if grid:
            xy = np.rint(xy / grid) * grid
        else:
            xy += rng.uniform(-0.005, 0.005, size=xy.shape)
        data[name] = {
            "take": name,
            "setup": plan["setup"],
            "ids": [0, 1, 2],
            "seq": list(range(n)),
            "mid_s": times.tolist(),
            "corners": xy.tolist(),
        }
        if name != "trial":
            data[name]["truth_deg"] = trajectory(t[:, None]).tolist()
    return data


class OpticalReference(unittest.TestCase):
    def test_independent_head(self):
        result = evaluate(fixture())
        self.assertEqual(result["status"], "resolved", result)
        for key in ["head_body", "head_floor"]:
            a, b = result["pairs"][key]["interval_deg"]
            self.assertLess(a, 0.44)
            self.assertGreater(b, 0.44)
        self.assertEqual(result["pairs"]["body_floor"]["status"], "unknown")

    def test_rigid_is_not_relative(self):
        result = evaluate(fixture(rigid=True))
        self.assertEqual(result["status"], "unknown")
        self.assertEqual(result["pairs"]["body_floor"]["status"], "resolved")
        self.assertEqual(result["pairs"]["head_body"]["interval_deg"][0], 0)

    def test_offset_and_quantization(self):
        for width, grid, offset in [(40, 0.25, 0), (160, 1, 0), (160, 0, 0.01)]:
            for rigid in [True, False]:
                with self.subTest(width=width, grid=grid, offset=offset, rigid=rigid):
                    self.assertEqual(
                        evaluate(fixture(width, grid, offset, rigid))["status"],
                        "unknown",
                    )
        self.assertEqual(evaluate(fixture(320, 0.0625))["status"], "resolved")

    def test_angle_wrap(self):
        d = fixture()
        # A constant 180 degree mounting offset crosses the angle cut.
        for name in ("trial", "known", "rigid"):
            p = np.array(d[name]["corners"])
            h = p[:, 2]
            p[:, 2] = 2 * h.mean(axis=1, keepdims=True) - h
            d[name]["corners"] = p.tolist()
        result = evaluate(d)
        self.assertEqual(result["status"], "resolved")
        self.assertAlmostEqual(
            result["pairs"]["head_body"]["sampled_pp_deg"], 0.44, delta=0.01
        )

    def test_invalid_capture(self):
        changes = [
            lambda d: d["trial"]["corners"].pop(),
            lambda d: d["trial"]["corners"][3].pop(),
            lambda d: d["trial"]["seq"].__setitem__(2, 1),
            lambda d: d["trial"]["mid_s"].__setitem__(2, d["trial"]["mid_s"][1]),
            lambda d: d["trial"]["corners"][2][1][0].reverse(),
            lambda d: d["trial"]["corners"][0][0][0].__setitem__(0, float("nan")),
            lambda d: d["trial"].update(ids=[1, 1, 2]),
            lambda d: d["trial"].update(take="known"),
            lambda d: d["trial"].update(corners=d["known"]["corners"]),
            lambda d: d["plan"].update(slip_deg=0.11),
            lambda d: d["plan"].update(qualified=False),
            lambda d: d["plan"].update(speed_dps=1),
            lambda d: d["plan"].update(timing_s=False),
            lambda d: d["plan"].pop("timing_s"),
            lambda d: d["known"]["truth_deg"][5].__setitem__(2, 2.0),
            lambda d: d.pop("rigid"),
            lambda d: d.pop("known"),
        ]
        for i, change in enumerate(changes):
            d = fixture()
            change(d)
            with self.subTest(index=i):
                self.assertEqual(evaluate(d)["status"], "unknown")


if __name__ == "__main__":
    unittest.main()
