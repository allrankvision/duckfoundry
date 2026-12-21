import unittest

from m2_exit_witness import supported


class Witness(unittest.TestCase):
    def setUp(self):
        self.rows = [
            {
                "ns": i * 10000000,
                "seq": i,
                "epoch": 3,
                "session": "run",
                "source": "model",
                "enabled": False,
                "posture_status": 0x105,
            }
            for i in range(3)
        ]
        self.rows[0]["posture_status"] = 0x109
        self.obs = [r.copy() for r in self.rows]
        self.result = {
            "steady_seat_us": 3000000,
            "unpowered_us": 3000000,
            "off_violations": 0,
            "first_bad": None,
        }

    def accepted(self):
        def check(rows, obs, session):
            self.assertEqual((len(rows), len(obs), session), (2, 2, "run"))
            return self.result

        return supported(self.rows, self.obs, "run", 1, 10000000, check)

    def test_ignore_future(self):
        self.rows[-1].clear()
        self.obs.pop()
        self.assertTrue(self.accepted())

    def test_evidence(self):
        for field, value in [
            ("steady_seat_us", 2999999),
            ("unpowered_us", 2999999),
            ("off_violations", 1),
            ("first_bad", {}),
            ("off_violations", False),
        ]:
            old = self.result[field]
            self.result[field] = value
            self.assertFalse(self.accepted())
            self.result[field] = old
        self.obs.clear()
        self.assertFalse(self.accepted())

    def test_idle_without_release(self):
        self.rows[1]["posture_status"] = 0x100
        self.assertFalse(self.accepted())

    def test_stream(self):
        for field, value in [
            ("epoch", 4),
            ("source", "device"),
            ("session", "other"),
            ("seq", 5),
        ]:
            self.obs[1][field] = value
            self.assertFalse(self.accepted())
            self.obs[1] = self.rows[1].copy()
        self.rows[1]["enabled"] = True
        self.assertFalse(self.accepted())
