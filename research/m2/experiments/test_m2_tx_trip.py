import unittest

import m2_tx_trip as trip


class FaultOrdering(unittest.TestCase):
    @unittest.skipUnless(
        (trip.YAW / "measured_seat_session.h").exists(), "archived yaw01"
    )
    def test_missing_feedback_and_stalled_release(self):
        self.assertEqual(
            list(trip.simulate()),
            [
                "early=0 blocked=90 latched=0 recorded=0 short=113 goal_stalls=2",
                "early=1 blocked=90 latched=90 recorded=90 short=113 goal_stalls=2",
            ],
        )
