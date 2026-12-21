"""Check a completed local m2_luwu_models run without loading any policy."""
import json
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUTPUT = ROOT/'runs/m2-luwu-models-20261221/report.json'


@unittest.skipUnless(OUTPUT.exists(), 'requires local m2_luwu_models run')
class Report(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = json.loads(OUTPUT.read_text())

    def test_layout(self):
        self.assertEqual(self.data['ids'], [10,11,12,13,14,30,31,32,33,20,21,22,23,24])
        self.assertEqual(len(self.data['sitstand']), 22)
        for row in self.data['sitstand']:
            self.assertEqual(len(row['obs']), 61)
            diffs = [b-a for a,b in zip(row['archive_deg'], row['new_deg'], strict=True)]
            self.assertEqual(len(diffs), 14)
            self.assertAlmostEqual(max(map(abs, diffs)), row['max_abs_deg'], places=4)
            self.assertAlmostEqual(diffs[5], row['neck_delta_deg'], places=4)

    def test_pairs(self):
        for panel in ('getup', 'direct'):
            rows = self.data[panel]
            self.assertEqual(len(rows), 16)
            self.assertEqual(len({r['entry_sha256'] for r in rows}), 8)
            for a,b in zip(rows[::2], rows[1::2]):
                self.assertEqual((a['model'], b['model']), ('archive','new'))
                for key in ('side','shape','entry_sha256','command_ms','feedback_ms','initial_tilt_deg'):
                    self.assertEqual(a[key], b[key])
            for r in rows:
                if r['stop'] == 'passed':
                    self.assertGreaterEqual(r['stand_s'], 10)
                    self.assertGreaterEqual(r['seat_s'], 3)
                    self.assertEqual(r['release']['seconds'], 3)
                    self.assertLessEqual(r['max_tracking_error_deg'], 4)


if __name__ == '__main__':
    unittest.main()
