import unittest

from m2_setup_window import MOTORS, match_setup


class SetupWindowTest(unittest.TestCase):
    def setUp(self):
        angles = [0.] * len(MOTORS)
        self.frames = [dict(kind="feedback", epoch=2, seq=i, imu_us=i, command_seq=0,
                            sample_us=(2**32 - 200000 + i*10000) % 2**32,
                            angles=angles, enabled=False, mask=32767) for i in range(50)]
        self.trace = dict(session="example", motor_ids=MOTORS, events=self.frames)
        self.status = dict(motors=MOTORS, mcu_seq=45, mcu_command_seq=0, bench_imu_us=45, angles=angles)

    def test_wrap_and_extra_newer_samples(self):
        rows = match_setup(self.status,self.trace)["events"]
        self.assertEqual((rows[0]["seq"], rows[-1]["seq"]), (2,45))

    def test_ambiguous_status(self):
        self.frames.append(self.frames[45].copy())
        with self.assertRaisesRegex(ValueError,"unique"):
            match_setup(self.status,self.trace)

    def test_reject_interrupted_setup(self):
        for field,value in (("enabled", True), ("seq", 5), ("epoch", 1), ("mask", 7), ("sample_us", 500000)):
            with self.subTest(field=field):
                old = self.frames[30][field]
                self.frames[30][field] = value
                with self.assertRaises(ValueError):
                    match_setup(self.status,self.trace)
                self.frames[30][field] = old
