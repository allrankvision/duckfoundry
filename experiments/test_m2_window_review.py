import json
from pathlib import Path
import unittest

from m2_window_review import extract, summarize


class TimingTest(unittest.TestCase):
    def test_redacted_runs(self):
        path = Path(__file__).parent / "fixtures/m2-encoder/setup-timing.json"
        runs = json.loads(path.read_text())
        self.assertEqual([summarize(r) for r in runs],
                         [(20, 89.65, 23.149, 0, 30), (20, 33.21, 21.499, 0, 13)])
        for run in runs:
            for row in run["windows"]:
                self.assertEqual(set(row), {"frames","duration_us","age_ms","response_ms","bytes"})
                self.assertGreaterEqual(row["duration_us"], 430000)
                self.assertIn(row["frames"], (44, 45))

    def test_invalid_samples(self):
        motors = list(range(15))
        angles = [0]*15
        rows = [dict(kind="feedback", enabled=False, mask=32767, watchdog=False,
                     imu_ok=True, servo_errors=[0]*15, angles=angles, epoch=1,
                     seq=i, sample_us=i*10000, imu_us=i, command_seq=1) for i in range(44)]
        raw = dict(enabled=False, arming=False, servo_alarms={}, raw_mask=32767, imu_ok=True,
                   mcu_watchdog=False, feedback_age_ms=1, motors=motors, mcu_seq=43,
                   bench_imu_us=43, mcu_command_seq=1, angles=angles)
        packet = dict(raw=raw, setup=dict(motor_ids=motors, events=rows), ms=12, size=400)
        self.assertEqual(extract(packet)["duration_us"], 430000)
        for key, bad in (("enabled", True), ("seq", 4), ("servo_errors", [2]*15),
                         ("epoch", 2), ("imu_ok", False), ("watchdog", True)):
            saved = rows[10][key]
            rows[10][key] = bad
            with self.assertRaises(ValueError):
                extract(packet)
            rows[10][key] = saved
