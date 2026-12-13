import json
import unittest
from pathlib import Path

from hardware_gate import assess
from hardware_panel import render
from hardware_summary import export


class SummaryTest(unittest.TestCase):
    def setUp(self):
        self.path = (
            Path(__file__).resolve().parents[1]
            / "datasets/hardware/observations-v1.json"
        )
        self.data = json.loads(self.path.read_text())

    def test_coverage(self):
        d = self.data
        self.assertEqual(sum(r["frames"] for r in d["runs"]), 76667)
        self.assertEqual(sum(r["missing_codes"] for r in d["runs"]), 9994)
        self.assertEqual(len(d["motors"]), 15)
        self.assertEqual(sum(m["state"] == "SUSPECT" for m in d["motors"]), 12)
        self.assertEqual(sum(m["state"] == "UNKNOWN" for m in d["motors"]), 3)
        self.assertTrue(assess(self.path, "duck-01"))
        for m in d["motors"]:
            self.assertAlmostEqual(m["powered_s"], 241.627820)
            self.assertAlmostEqual(m["coded_s"], 177.537819)

    def test_evidence_layers(self):
        events = self.data["events"]
        self.assertEqual(len(events), 5)
        self.assertEqual(sum(e["history_match"] for e in events), 4)
        self.assertTrue(
            all(
                e["context"]["next_code"] == 0 and e["root_cause"] is None
                for e in events
            )
        )
        (paired,) = [e for e in events if e["evidence"] == "paired"]
        self.assertEqual(
            (paired["motor"], paired["status"], paired["code"]), (24, 2, 2)
        )
        self.assertEqual(paired["context"]["next_off_ms"], 9.269)
        self.assertEqual(paired["context"]["host_gap_ms"], 88.269)

    def test_release_and_render(self):
        d = self.data
        d["device"] = "</script><script>alert(1)</script>"
        d["sources"][0]["file"] = "private/location"
        self.assertNotIn(d["device"], render(d))
        summary = export(d)
        self.assertNotIn("private/location", json.dumps(summary))
        self.assertEqual(summary["device"], "duck-01")
        d["stand_allowed"] = True
        with self.assertRaises(ValueError):
            export(d)
