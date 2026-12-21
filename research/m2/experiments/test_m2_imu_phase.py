import unittest

from m2_imu_phase import ROOT, run, summarize


@unittest.skipUnless((ROOT / "evidence.sha256").exists(), "requires archived traces")
class PhaseReplay(unittest.TestCase):
    def test_isolated_repeat(self):
        rows = list(run())
        stats = summarize(rows)
        self.assertEqual(len(rows), 21958)
        self.assertEqual(stats["Starting"]["error_16"], 6)
        self.assertEqual(sum(v["changed_goal"] for v in stats.values()), 166)
        self.assertEqual(sum(v["baseline_diff"] for v in stats.values()), 185)
        self.assertEqual(stats["Transfer"]["both_diff"], 12)
        self.assertEqual(stats["Transfer"]["peak_baseline"], 6)
        self.assertEqual(stats["Holding"]["changed_goal"], 109)
        self.assertEqual(stats["Descending"]["changed_goal"], 0)
        self.assertEqual(
            [r[1] for r in rows if r[2] == "Holding" and r[3] != r[4]], [5461, 9485]
        )
        self.assertEqual(
            [r[3:8] for r in rows if r[2] == "Seated" and r[3] != r[4]],
            [(9, 8, 0, 0, 1)] * 6,
        )
        comparable = [r for r in rows if r[7] and not r[-1]]
        self.assertEqual(min(20000 - r[9] for r in comparable), 4001)
        self.assertEqual(max(r[8] for r in comparable), 4)
