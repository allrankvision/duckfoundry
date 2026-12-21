import tempfile
import unittest
import zipfile
from pathlib import Path

import m2_stock_match as stock

RUNS = Path(__file__).resolve().parents[1] / "runs"
WHEEL = (
    RUNS / "m2-goal-p0batchclient-20261220/arduino_router_bridge-0.5.0-py3-none-any.whl"
)
DIST = "arduino_router_bridge-0.5.0.dist-info"


class Match(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.root = Path(d.name).resolve()

    def test_paths(self):
        r = self.root
        self.assertIsNone(stock.read(r, "missing"))
        with self.assertRaises(FileNotFoundError):
            stock.read(r, "missing/name")
        (r / "file").write_bytes(b"data")
        (r / "link").symlink_to(r / "file")
        (r / "dir").symlink_to(r)
        (r / "second").hardlink_to(r / "file")
        for key in ("link", "dir/missing", "file", "../missing", "/missing", "./file"):
            with self.subTest(key=key), self.assertRaises((OSError, ValueError)):
                stock.read(r, key)
        with self.assertRaises(ValueError):
            stock.release(r, {"regular": {}, "absent": []})

    def test_discover_scopes_claims_and_refuses_links(self):
        key = "arduino/app_utils/app.py"
        a = self.root / "arduino_a-1.dist-info"
        b = self.root / "arduino_b-2.dist-info"
        a.mkdir()
        b.mkdir()
        for folder in (a,b):
            (folder / "RECORD").write_text(key + ",,\n")
        self.assertEqual(stock.discover(self.root),
                         {"app_utils": [a.name,b.name], "router_bridge": []})
        (a / "RECORD").write_text(key + ",,\ninvalid\n")
        with self.assertRaises(ValueError):
            stock.discover(self.root)
        (a / "RECORD").unlink()
        (a / "RECORD").symlink_to(b / "RECORD")
        with self.assertRaises((ValueError, OSError)):
            stock.discover(self.root)
        (self.root / "alias").symlink_to(self.root)
        with self.assertRaises(OSError):
            stock.discover(self.root / "alias")

    @unittest.skipUnless(WHEEL.is_file(), "requires original wheel")
    def test_bridge(self):
        self.assertEqual(
            stock.sha(WHEEL.read_bytes()),
            "b7d280d239d471d7b28d5690467129dd0bc0b74177b25c505d565b8c980c991b",
        )
        with zipfile.ZipFile(WHEEL) as z:
            for name in [
                DIST + "/METADATA",
                DIST + "/RECORD",
                *("arduino/router_bridge/" + k for k in stock.PINS["router_bridge"]),
            ]:
                p = self.root / name
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_bytes(z.read(name))

        def check():
            return stock.library(self.root, "router_bridge", DIST)

        result = check()
        self.assertEqual(result["differing"], [])
        self.assertTrue(result["bridge_version_matches"])
        self.assertEqual(stock.discover(self.root)["router_bridge"], [DIST])
        self.assertEqual(result["record_conflicts"], [])
        self.assertEqual(result["record_incomplete"], [])
        record = self.root / DIST / "RECORD"
        original = record.read_text()
        for old, new in (("sha256=SAK", "sha256=ZAK"), (",18663", ",18662")):
            record.write_text(original.replace(old,new))
            report = check()
            self.assertEqual(report["differing"], [])
            self.assertEqual(report["record_conflicts"], ["connection.py"])
        record.write_text(original)
        self.assertFalse(
            result["loaded_version_verified"] or result["hardware_clearance"]
        )
        target = self.root / "arduino/router_bridge/connection.py"
        target.write_bytes(b"raise RuntimeError('never import')")
        self.assertEqual(check()["differing"], ["connection.py"])
        record = self.root / DIST / "RECORD"
        saved = record.read_bytes()
        for fail in (b"", saved + saved, saved.replace(b"connection.py", b"x.py")):
            record.write_bytes(fail)
            with self.assertRaises(ValueError):
                check()
        record.write_bytes(saved)
        meta = self.root / DIST / "METADATA"
        meta.write_bytes(b"Version: 0.5.0\n" + meta.read_bytes())
        with self.assertRaises(ValueError):
            check()
