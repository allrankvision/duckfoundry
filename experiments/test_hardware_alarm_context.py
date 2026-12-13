import json
import unittest
from pathlib import Path

from hardware_alarm_context import pwm, quantile


class KneeTest(unittest.TestCase):
    def test_direction_bit(self):
        self.assertEqual(pwm([1072, 18]), [4.8, 1.8])
        self.assertEqual(pwm([1024, 1000]), [0, 100])
        self.assertEqual(quantile([1, 2, 2, 4], 2), 0.75)

    def test_missing_or_malformed(self):
        for values in (None, [None, 0], [0], [0, True], [0, 1001], [2048, 0], [-1, 0]):
            self.assertIsNone(pwm(values))
        self.assertIsNone(quantile([], 0))

    def test_context_summary(self):
        path = (
            Path(__file__).resolve().parents[1]
            / "datasets/hardware/knee-context-v1.json"
        )
        data = json.loads(path.read_text())
        self.assertEqual(sum(data["phase_frames"].values()), 17769)
        by_motor = {r["motor"]: r for r in data["events"]}
        self.assertEqual(set(by_motor), {11, 13, 21, 24, 31})
        self.assertIsNone(by_motor[13]["knee_duty_pct"])
        self.assertEqual(by_motor[24]["phase"], "hold")
        self.assertEqual(by_motor[24]["control_frames"], 706)
        self.assertEqual(by_motor[24]["same_or_higher_both"], 704)
