"""Regression tests for the isolated, single-file host change."""

import json
import tempfile
import unittest
from pathlib import Path

import m2_lease_candidate as m


class LeaseTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.dest = Path(tmp.name) / "pair"
        cls.report = m.build(cls.dest)

    def test_change_scope(self):
        src = (self.dest / "full/python" / m.ACCESS).read_bytes()
        lite = (self.dest / "lite/python" / m.ACCESS).read_bytes()
        self.assertEqual(m.candidate(src), lite)
        self.assertNotIn(b"m2_luwu_host", lite)
        with self.assertRaises(ValueError):
            m.candidate(src + b"\n")
        original = lite.split(b"\n\ndef _m2_snapshot(")[0]
        self.assertEqual(original.count(b"_m2_snapshot(self.controller)"), 2)
        self.assertEqual(
            original.replace(
                b"_m2_snapshot(self.controller)", b"self.controller.status()"
            ),
            src,
        )

    def test_guards(self):
        full, lite = [
            (self.dest / (arm + ".json")).read_bytes() for arm in ("full", "lite")
        ]
        self.assertEqual(full, lite)
        self.assertEqual(self.report["cases"], 360)
        self.assertFalse(self.report["hardware_clearance"])
        self.assertEqual(self.report["heartbeat"], 18)
        self.assertEqual(
            self.report["actions"],
            {
                "running": 88,
                "cancelled": 102,
                "blocked": 2,
                "completed": 25,
                "failed": 8,
            },
        )
        for key, value in self.report["counters"].items():
            _, _, rx, echo = key.split("/")
            reject = int(rx) >= 150000 or int(echo) > 150000
            self.assertEqual(value, "cancelled" if reject else "running")
        a, b = json.loads(full), json.loads(lite)
        b["cases"]["move/fault/5000/5000"]["action"]["state"] = "running"
        with self.assertRaisesRegex(ValueError, "move/fault"):
            m.compare([a, b])

    def test_inventory(self):
        with self.assertRaises(FileExistsError):
            m.build(self.dest)
        with tempfile.TemporaryDirectory() as t:
            root = Path(t)
            p = root / m.ACCESS
            p.write_bytes(b"a")
            pins = {m.ACCESS: m.sha(b"a")}
            m.verify(root, pins)
            p.write_bytes(b"b")
            with self.assertRaises(ValueError):
                m.verify(root, pins)
            p.unlink()
            p.symlink_to(self.dest / "lite/python" / m.ACCESS)
            with self.assertRaises(ValueError):
                m.verify(root, self.report["pins"]["lite"] | pins)
            with self.assertRaises(ValueError):
                m.verify(root, {m.ACCESS: m.sha(p.read_bytes())})


if __name__ == "__main__":
    unittest.main()
