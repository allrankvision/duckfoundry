import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

import m2_runtime_layers as layers
import m2_stock_match as stock
from test_m2_stock_match import WHEEL, DIST


class RuntimeLayers(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.base = self.root / "base"
        self.site = self.root / "site"
        self.base.mkdir()
        self.site.mkdir()

    def test_bridge_shadow(self):
        with zipfile.ZipFile(WHEEL) as wheel:
            for key in [f"arduino/router_bridge/{k}" for k in stock.PINS["router_bridge"]] + [
                DIST + "/METADATA", DIST + "/RECORD"
            ]:
                dst = self.base / key
                dst.parent.mkdir(exist_ok=True, parents=True)
                dst.write_bytes(wheel.read(key))
        result = layers.compare(self.site, self.base)
        row = result["layers"]["base"]["router_bridge"]
        self.assertTrue(row["stock_subset_matches"])
        self.assertEqual(row["stock_subset_metadata"]["record_conflicts"], [])
        self.assertFalse(result["hardware_clearance"])
        self.assertFalse(result["loaded_version_verified"])
        self.assertEqual(result["multiple_locations"], [])
        key = Path("arduino/router_bridge/bridge.py")
        (self.site / key).parent.mkdir(parents=True)
        (self.site / key).write_text("raise Exception('never import')")
        (self.base / key).write_text("changed")
        result = layers.compare(self.site, self.base)
        self.assertEqual(result["multiple_locations"], ["router_bridge"])
        self.assertEqual(result["layers"]["venv"]["router_bridge"]["arduino_record_claimants"], 0)
        row = result["layers"]["base"]["router_bridge"]
        self.assertFalse(row["stock_subset_matches"])
        self.assertEqual(row["stock_subset_metadata"]["record_conflicts"], ["bridge.py"])

    def test_alternate_requires_utils(self):
        pkg = self.base / "arduino/app_utils"
        pkg.mkdir(parents=True)
        with patch.object(layers, "BRICKS_0131", {k: stock.sha(k.encode()) for k in layers.BRICKS_0131}):
            for leaf in layers.BRICKS_0131:
                (pkg / leaf).write_text(leaf)
            row = layers.inspect_site(self.base)["app_utils"]
            self.assertTrue(row["bricks_0131_subset_matches"])
            self.assertFalse(row["stock_subset_matches"])
            (pkg / "utils.py").unlink()
            self.assertFalse(layers.inspect_site(self.base)["app_utils"]["bricks_0131_subset_matches"])

    def test_missing_link_and_same_site(self):
        (self.site / "arduino").symlink_to(self.base)
        with self.assertRaises(OSError):
            layers.compare(self.site, self.base)
        with self.assertRaises(ValueError):
            layers.compare(self.base, self.base)
        with self.assertRaises(FileNotFoundError):
            layers.compare(self.base, self.root / "missing")

    def test_changing_site(self):
        with patch.object(layers, "inspect_site", side_effect=[{}, {}, {}, {"changed": True}]):
            with self.assertRaisesRegex(ValueError, "snapshot changed"):
                layers.compare(self.site, self.base)
