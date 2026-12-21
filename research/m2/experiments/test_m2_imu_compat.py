import struct
import unittest

if __package__:
    from .m2_imu_compat import decode
else:
    from m2_imu_compat import decode


def frame(version=2, axes=(0, 0, -16384, 0, 0, 0), flags=1, age=5000):
    return (struct.pack("<4sBBHIII", b"DQS2", version, flags, 32767, 7, 1000,
                        (1000 - age) % (1 << 32)) + bytes(28)
            + struct.pack("<6h", *axes) + bytes(180))


class TestImu(unittest.TestCase):
    def test_signed_axes_and_wrap(self):
        for version, scale in [(2, 16384), (3, 4096)]:
            for axis in range(3):
                for sign in [-1, 1]:
                    a = [0, 0, 0]
                    a[axis] = sign * scale
                    for tail in [0, 19, 21]:
                        packet = frame(version, (*a, -32, 16, 64), age=20000)
                        s = decode(packet + bytes(tail), expected_version=version)
                        self.assertEqual(s.acc_raw, tuple(a))
                        self.assertEqual(s.acc_ms2[axis], sign * 9.8)
                        self.assertEqual(s.gyro_dps, (-1, .5, 2))
                        self.assertEqual(s.imu_us, 2**32 - 19000)

    def test_range(self):
        for version, scale in [(2, 16384), (3, 4096)]:
            for axis in range(6):
                for end in (-32768, 32767):
                    axes = [1] * 6
                    axes[axis] = end
                    with self.assertRaises(ValueError):
                        decode(frame(version, axes), expected_version=version)
            sample = decode(frame(version, (32766, -32767, 0, 0, 0, 0)),
                            expected_version=version)
            self.assertEqual(sample.acc_ms2[:2], (32766*9.8/scale, -32767*9.8/scale))

    def test_rejected(self):
        p = frame()
        for bad in (None, p[:-1], p + bytes(1), p + bytes(6), p + bytes(20),
                    p + bytes(18) + b'X', p + bytes(19) + b'XX', b'DQS1' + p[4:],
                    frame(1), frame(3), frame(4), frame(flags=0), frame(flags=129),
                    p[:6] + b'\xff\xff' + p[8:], p[:6] + bytes(2) + p[8:],
                    frame(age=-1), frame(age=20001), frame(axes=[0]*6),
                    frame(axes=[0]*5+[1]), p[:-4] + struct.pack('<f', float('nan'))):
            with self.assertRaises(ValueError):
                decode(bad, expected_version=2)
        for version in (1, 3, 4, 2.0, None):
            with self.assertRaises(ValueError):
                decode(p, expected_version=version)


if __name__ == "__main__":
    unittest.main()
