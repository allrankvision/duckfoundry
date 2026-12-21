import unittest

import m2_imu_phase
import m2_stand_deadline
import numpy as np
from m2_hold_gate import gate
from m2_settling import ROOT


@unittest.skipUnless(
    (ROOT / "evidence.sha256").exists(), "requires local historical inputs"
)
class Dwell(unittest.TestCase):
    def test_same_command_prefix(self):
        events = []
        faults = 0
        for name, rows, lines in m2_imu_phase.replay(dwell=True):
            for line in lines:
                (
                    seq,
                    _phase,
                    masked,
                    end,
                    event,
                    dwell,
                    same,
                    error,
                    _base,
                    fade,
                    dt,
                    di,
                ) = line.split()
                events.append((name, seq))
                if event == "fault":
                    faults += 1
                    self.assertEqual((error, int(end) - int(seq)), ("23", 1))
                    self.assertEqual(max(int(dt), int(di)), 21)
                if event in ("fade", "release"):
                    self.assertGreaterEqual(
                        int(dwell), 10000000 if event == "fade" else 3000000
                    )
                if name == "yaw02" and seq == "8453":
                    self.assertEqual(
                        (masked, end, event, dwell, same, fade),
                        ("1", "9360", "fade", "10009996", "1", "0"),
                    )
        self.assertEqual(faults, 454)
        self.assertIn(("yaw02", "8453"), events)
        self.assertEqual(len(set(events)), 8594)
        self.assertEqual(len(events), 8594)

    def test_separate_evidence(self):
        runs = m2_stand_deadline.run(hold_inputs=True)
        self.assertEqual(
            [gate(r["hold"])["first_uninterrupted_hit"] for r in runs],
            [None, None, None, 5431, 9454, None],
        )
        rows = runs[4]["hold"]
        i = 8453 - rows[0]["seq"]
        self.assertFalse(rows[i]["slow"])
        rows[i].update(
            imu_us=rows[i - 1]["imu_us"], fresh=False, gyro=rows[i - 1]["gyro"]
        )
        # Independent projection uses archived geometry, not recomputed feet.
        result = gate(rows, np.array([r["gyro"] for r in rows]))
        self.assertEqual(result["repeat_frames"], [8453])
        self.assertEqual(result["hit"], 9360)
        self.assertFalse(result["uninterrupted_at_hit"])
        self.assertEqual(result["first_uninterrupted_hit"], 9454)
