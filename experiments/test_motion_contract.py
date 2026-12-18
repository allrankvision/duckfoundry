"""Contract scenarios. All caps and numbers below are synthetic test inputs."""

import unittest
from dataclasses import replace

from motion_contract import ZERO, Preview, Request

POSE = {"stand": ZERO, "crouch": ZERO, "hold": ZERO}
SIM = {
    **POSE,
    "step": (0.03, 0, 0),
    "turn": (0, 0, 0.2),
    "velocity": (0.1, 0, 0.2),
    "stop": ZERO,
}


class Motion(unittest.TestCase):
    def setUp(self):
        self.gate = Preview("test", SIM, 100)
        self.req = Request("test", 1, 10, 80, "velocity", (0.04, 0, 0))

    def send(self, r, pose="standing", t=10):
        return self.gate.submit(r, observed=pose, now_ms=t)

    def test_seated_to_standing_to_turn_to_seated(self):
        for seq, action, vector, start, end in [
            (0, "stand", ZERO, "seated", "standing"),
            (1, "turn", (0, 0, 0.1), "standing", "standing"),
            (2, "step", (0.01, 0, 0), "standing", "standing"),
            (3, "crouch", ZERO, "standing", "seated"),
        ]:
            r = replace(
                self.req, seq=seq, action=action, vector=vector, issued_ms=1000 * seq
            )
            self.assertEqual(self.send(r, start, 1000 * seq), action)
            self.gate.complete(seq=seq, observed=end, now_ms=1000 * seq + 800)

    def test_renewal_and_latched_stop(self):
        self.send(self.req)
        next_req = replace(self.req, seq=2, issued_ms=50)
        self.send(next_req, "moving", 60)
        self.assertEqual(self.gate.tick(129), "velocity")
        self.assertEqual(self.gate.tick(130), "stop")
        with self.assertRaises(ValueError):
            self.send(replace(self.req, seq=3, issued_ms=130), t=130)
        for seq, pose in ((2, "moving"), (1, "standing")):
            with self.assertRaises(ValueError):
                self.gate.complete(seq=seq, observed=pose, now_ms=131)
        self.gate.complete(seq=2, observed="standing", now_ms=132)
        self.assertIsNone(self.gate.active)

    def test_stop_while_pose_unknown_and_no_sitting_while_walking(self):
        self.send(self.req)
        with self.assertRaises(ValueError):
            self.send(replace(self.req, seq=2, action="crouch", vector=ZERO))
        self.send(replace(self.req, seq=3, action="stop", vector=ZERO), "unknown")
        self.assertEqual(self.gate.tick(100), "stop")

    def test_start_and_replay(self):
        with self.assertRaises(ValueError):
            self.send(self.req, "seated")
        with self.assertRaises(ValueError):
            self.send(self.req)
        self.send(replace(self.req, seq=2))
        with self.assertRaises(ValueError):
            self.send(self.req)
        self.gate = Preview("new", SIM, 100)
        with self.assertRaises(ValueError):
            self.send(self.req)

    def test_malformed_and_out_of_range(self):
        for field in [
            {"version": "old"},
            {"seq": True},
            {"seq": -1},
            {"issued_ms": 11},
            {"valid_ms": 0},
            {"valid_ms": 101},
            {"action": "jump"},
            {"vector": ZERO},
            {"vector": (0, 0.01, 0)},
            {"vector": (float("nan"), 0, 0)},
            {"vector": (True, 0, 0)},
            {"vector": (0.101, 0, 0)},
            {"vector": (1,)},
        ]:
            self.gate = Preview("test", SIM, 100)
            with self.subTest(field=field), self.assertRaises(ValueError):
                self.send(replace(self.req, **field))
        with self.assertRaises(ValueError):
            self.send(replace(self.req, seq=2), t=90)
        with self.assertRaises(ValueError):
            self.gate.tick(89)

    def test_unknown_board_and_pose_only_caps(self):
        for caps in ({}, POSE):
            self.gate = Preview("test", caps, 100)
            with self.assertRaises(ValueError):
                self.send(self.req)
        for caps in (
            {"step": (0.02, 0, 0)},
            {"turn": (0.1, 0, 0), "stop": ZERO},
            {"stand": (0, 0, 0.1)},
        ):
            with self.assertRaises(ValueError):
                Preview("test", caps, 100)
