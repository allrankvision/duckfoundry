"""The local tap can block an idle request only. All data here are synthetic."""
import unittest

from m2_local_start_review import filter_request


def frames(n):
    return [dict(seq=j, session="fixture", epoch=0, sample_us=j * 10000,
                 imu_us=j * 10000, imu_ok=True, enabled=False, ns=(j+n-1)*10000000,
                 source="model", kind="feedback", gyro_corrected=[0., 0., 0.])
            for j in range(n)]


class LocalStartReview(unittest.TestCase):
    def test_cannot_create_or_withdraw_active_request(self):
        for state in ("starting", "capturing", "rising", "holding", "fault"):
            for stand in (True, False):
                self.assertIs(filter_request(stand, state, None, []), stand)
        for stand in (False, None, 1):
            self.assertIs(filter_request(stand, "idle", None, []), False)

    def test_examine_entire_local_suffix(self):
        for n in (1, 2, 3):
            for j in range(n):
                data = frames(n)
                data[j]["gyro_corrected"] = [0., 2., 0.]
                self.assertTrue(filter_request(True, "idle", data[0], data))
                data[j]["gyro_corrected"][2] = .001
                self.assertFalse(filter_request(True, "idle", data[0], data))

    def test_unobserved_or_invalid_sample(self):
        data = frames(3)
        for bad in (None, [], data[:2], data[::2], data[::-1], frames(4)):
            self.assertFalse(filter_request(True, "idle", data[0], bad))
        for key, value in (("session", "other"), ("epoch", 1), ("enabled", True),
                           ("source", "device"), ("imu_us", 0), ("seq", 2),
                           ("sample_us", 9999), ("imu_ok", False), ("seq", True),
                           ("gyro_corrected", [0., 0., float("nan")]),
                           ("gyro_corrected", [0., 0.])):
            with self.subTest(key=key, value=value):
                rows = frames(3)
                rows[1][key] = value
                self.assertFalse(filter_request(True, "idle", rows[0], rows))
        for ns in (19999999, 20000001, 30000000):
            rows = frames(3)
            rows[0]["ns"] = ns
            self.assertFalse(filter_request(True, "idle", rows[0], rows))

    def test_delayed_quiet_reading_precedes_local_motion(self):
        for before, now in ((.086729, 2.036953), (1.278797, 2.800522)):
            rows = frames(2)
            rows[0]["gyro_corrected"][1] = before
            rows[1]["gyro_corrected"][1] = now
            self.assertFalse(filter_request(True, "idle", rows[0], rows))
            self.assertTrue(filter_request(True, "starting", rows[0], rows))


class Sampled(unittest.TestCase):
    def test_no_lookahead(self):
        from m2_local_start_review import sampled_veto
        u, v = [0., 0., 0.], [1.1, 0., 0.]
        readings = [(10000, u), (20000, v)]
        self.assertFalse(sampled_veto(21000, readings, project=False))
        self.assertTrue(sampled_veto(21000, readings, project=True))
        for invalid in [[], [(0, v)], [(10000, u), (10000, v)],
                        [(0, u), (21001, v)], [(0, u), (11000, v)],
                        [(0, u), (20000, [0, 0, float("nan")])]]:
            self.assertTrue(sampled_veto(21000, invalid, project=False))

    def test_horizon_and_turn(self):
        from m2_local_start_review import sampled_veto
        u = [1, 0, 0]
        for v, stop in [([1.5, 0, 0], False), ([0, 1, 0], True),
                        ([2.01, 0, 0], True), ([True, 0, 0], True)]:
            self.assertEqual(sampled_veto(22000, [(10000, u), (20000, v)], project=True), stop)
        self.assertTrue(sampled_veto(22001, [(10000, u), (20000, u)], project=True))


class PublicationSchedule(unittest.TestCase):
    def test_wrap_repeat_and_publication_delay(self):
        from m2_local_start_review import publication_schedule
        first = (1 << 32) - 100
        rows = [(first, first - 5), (9901, 9800), (19900, 9800), (29900, 29899)]
        self.assertEqual(publication_schedule(rows, 4, wait_for_frame=False),
                         [-5, 9900, 9900, 29999])
        self.assertEqual(publication_schedule(rows, 4, wait_for_frame=True),
                         [-5, -5, 9900, 29999])

    def test_reject_invalid_clocks_and_short_trace(self):
        from m2_local_start_review import publication_schedule
        for rows in ([], [(0, 0)], [(1, 1), (1, 1)], [(1, 1), (0, 0)],
                     [(0, 1), (10000, 9999)], [(1, 1), (10001, 0)],
                     [(0, False), (10000, 1)], [(-1, 0), (10000, 0)],
                     [(0, 0), (10000, 1 << 32)]):
            with self.assertRaises(ValueError):
                publication_schedule(rows, 2, wait_for_frame=True)
