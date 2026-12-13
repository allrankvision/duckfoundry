import json
from pathlib import Path
import unittest

from m2_release_timing import summarize, timing


class ReleaseTiming(unittest.TestCase):
    def setUp(self):
        self.frames = [dict(enabled=i<0, seq=i%2**32, sample_us=(i*10000)%2**32,
                            epoch=0, ns=(i+1)*10000000) for i in range(-1,301)]

    def test_separate_clocks(self):
        for r in self.frames[24:]:
            r["ns"] += 155797344
        a = timing(self.frames)
        self.assertEqual((a["host_breaks"],a["mcu_breaks"]),(1,0))
        self.assertEqual(a["longest"]["start_relative_us"],220000)
        del self.frames[201]
        self.assertEqual(timing(self.frames)["mcu_breaks"],1)

    def test_edge_and_truncated_recording(self):
        self.frames[0]["ns"] -= 65000000
        self.assertEqual(timing(self.frames)["host_breaks"],1)
        with self.assertRaises(ValueError):
            timing(self.frames[:-1])
        self.frames[50]["epoch"] = 1
        with self.assertRaises(ValueError):
            timing(self.frames)

    def test_six_recordings(self):
        p = Path(__file__).parent/"fixtures/m2-encoder/release-timing.json"
        rows = summarize(json.loads(p.read_text()))
        self.assertEqual([r[1] for r in rows], [1,1,0,1,0,1])
        self.assertEqual([r[2] for r in rows], [0]*6)
        self.assertEqual(rows[3][3:],(165.797,9.932))
