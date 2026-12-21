"""Check the timestamp constraints with an independent pairwise calculation."""

import unittest
from pathlib import Path

import m2_pick_wire as wire
import numpy as np


class PickWireTest(unittest.TestCase):
    def test_times(self):
        self.assertEqual(wire.floor_us(240, 1000000), 2278)
        self.assertEqual(wire.floor_us(240, 2000000), 1138)
        self.assertEqual(wire.floor_us(80, 2000000), 378)
        self.assertEqual(wire.floor_us(0, 1000000), 0)
        with self.assertRaises(ValueError):
            wire.floor_us(240, 0)

    def test_pairwise(self):
        rng = np.random.default_rng(78274)
        for ppm in (0, 1500, 10000, 50000):
            m = np.cumsum(rng.integers(9000, 11000, size=71))
            h = 10**12 + 1000 * m + rng.integers(1000000, 8000000, size=len(m))
            adopted = m[::2]
            submit = h[::2] - rng.integers(4000000, 13000000, size=len(adopted))
            want = max(
                (int(tx) - int(rx) - 8000) * 1000 - (1000000 * dt + ppm * abs(dt))
                for y, tx in zip(adopted, submit, strict=True)
                for x, rx in zip(m, h, strict=True)
                for dt in [int(y - x) - 378 - 2278 - 1138]
            )
            self.assertEqual(
                wire.anchors(m, h, adopted, submit, 1138, 378, 2278, ppm), want
            )
            floor = wire.decode_age(m, h, 1138, ppm)
            for j in range(len(h)):
                self.assertEqual(
                    floor[j],
                    1138
                    + max(
                        0,
                        max(
                            ((int(h[j] - h[a]) - 8000) * 1000) // (1000000 + ppm)
                            - int(m[j] - m[a])
                            for a in range(j + 1)
                        ),
                    ),
                )

    def test_boundary(self):
        # Both MCU events coincide. At exactly 8 us the two host pads touch.
        m = np.array([1000], dtype=np.int64)
        rx = m * 1000
        for n in (-1, 0, 1):
            self.assertEqual(
                wire.anchors(m, rx, m + 30, rx + 8000 + n, 10, 10, 10, 1500), n * 1000
            )
        with self.assertRaisesRegex(ValueError, "order"):
            wire.anchors(m.repeat(2), rx.repeat(2), m, rx, 1, 2, 3, 0)

    def test_archive(self):
        base = Path(__file__).resolve().parents[1] / "runs"
        for batch, label, n in [("rt", "rt01", 247), ("rt02", "rt02", 241)]:
            data = wire.review(
                base / f"m2-controller-20261219-p0-{batch}" / "probe01", label
            )
            self.assertEqual(data["in_window"], 89999)
            self.assertFalse(data["hardware_clearance"])
            rows = {
                (r["bps"], r["reply_bytes"], r["ppm"]): r for r in data["conditions"]
            }
            target = rows[2000000, 240, 10000]
            self.assertEqual(target["after_pick"], n)
            self.assertGreater(rows[460800, 240, 10000]["max_excess_ps"], 0)
            self.assertNotIn("after_pick", rows[460800, 240, 10000])
            if label == "rt02":
                a, b = target["examples"]
                self.assertEqual([a["taken"], b["taken"]], [6957, 157156])
                self.assertEqual(b["command"], 78274)
                self.assertEqual(b["after_pick_floor_us"], 161)
                for key in ((2000000, 0, 10000), (2000000, 240, 50000)):
                    self.assertLess(rows[key]["examples"][1]["after_pick_floor_us"], 0)


if __name__ == "__main__":
    unittest.main()
