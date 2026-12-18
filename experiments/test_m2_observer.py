"""Synthetic checks of the causal dynamic identification inputs."""

import unittest
from types import SimpleNamespace

import numpy as np
from m2_release_observer import Start, fuse, quantize, velocity

CAL = {"acc_offset_ms2": [0.0] * 3, "gyro_zero_dps": [0.0] * 3}


def sample():
    t = np.linspace(-0.1, 0, 11)
    return Start(
        t,
        np.outer(t, np.arange(14)),
        np.array([0, 0, -1.0]),
        t.copy(),
        np.zeros((11, 3)),
        CAL,
    )


class Dynamics(unittest.TestCase):
    def test_linear_velocity_and_uncentered_clock(self):
        s = sample()
        _, q = velocity(s, "slope")
        np.testing.assert_allclose(np.degrees(q), np.arange(14))
        with self.assertRaises(ValueError):
            velocity(s, "slope", 5)

    def test_source_duplicates_and_deadband(self):
        s = sample()
        s.imu[-2] = s.imu[-3]
        s.gyro[-2] = 10.0
        s.q[:] = 0
        s.q[-1] = 0.088
        g, v = velocity(s, "robust")
        np.testing.assert_array_equal(g, 0)
        np.testing.assert_array_equal(v, 0)

    def test_units_sign_saturation(self):
        a, g = quantize(
            CAL, np.array([0.0, -9.8, 100.0]), np.array([100.0, 2000.0, -2000.0])
        )
        np.testing.assert_array_equal(a, [0, -16384, 32767])
        np.testing.assert_array_equal(g, [3200, 32767, -32768])

    def test_filter_clock_and_seed(self):
        start = sample()
        trace = []

        class Filter:
            gravity_tau_s = 0.3
            gyro_alpha = 0.5

            def __init__(self, calibration):
                self._imu = SimpleNamespace(_gravity=[1, 0, 0])

            def update(self, *args, timestamp, imu_timestamp):
                trace.append(imu_timestamp)
                return {
                    "imu_fusion_updated": timestamp == imu_timestamp,
                    "grav": self._imu._gravity,
                }

        proc = SimpleNamespace(SignalFilter=Filter)
        imu = SimpleNamespace(ImuCorrection=dict, FRAME="synthetic")
        raw = np.zeros((2, 3))

        def run(times):
            return fuse(start, np.array(times), raw, raw, proc=proc, imu=imu)

        np.testing.assert_allclose(run([0.01, 0.02]), [start.g, start.g])
        np.testing.assert_allclose(trace, [1, 1.01, 1.02])
        for times in [[0, 0.01], [0.01, 0.01]]:
            with self.assertRaises(ValueError):
                run(times)
