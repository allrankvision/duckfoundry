import unittest

import m2_fifo_payload as payload
from m2_fifo_join import tx


@unittest.skipUnless(
    (tx.CORE / "zephyrSerial.cpp").exists()
    and (tx.YAW / "scs_bus.h").exists(),
    "local yaw01 and Zephyr archive",
)
class GoalBytes(unittest.TestCase):
    def test_goal_binding(self):
        for guarded in (False, True):
            raw = payload.run(guarded)
            self.assertEqual(payload.review(raw, guarded), 744)
            with self.assertRaises(ValueError):
                payload.review(raw.split("\n", 1)[1], guarded)
            with self.assertRaises(ValueError):
                payload.review(raw.replace("fffffe", "ff00fe", 1), guarded)
