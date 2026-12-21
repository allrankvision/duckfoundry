"""Compare synthetic samples to two local stock wire.py snapshots (Python 3.12)."""
from pathlib import Path
import runpy
import sys

from m2_imu_compat import decode
from test_m2_imu_compat import frame


def main(old, new):
    v2, v3 = [runpy.run_path(str(Path(d) / "python/wire.py"))["decode_state"]
              for d in (old, new)]
    checked = 0
    for axis in range(3):
        for sign in (-1, 1):
            for tail in (0, 19, 21):
                pair = []
                for version, scale in ((2, 16384), (3, 4096)):
                    acc = [0] * 3
                    acc[axis] = scale * sign
                    packet = frame(version, (*acc, -32, 16, 64)) + bytes(tail)
                    sample = decode(packet, expected_version=version)
                    pair.append((sample.acc_ms2, sample.gyro_dps))
                    for reference in ((v2, v3) if version == 2 else (v3,)):
                        ref = reference(packet)
                        if pair[-1] != (ref.acc, ref.gyro):
                            raise ValueError("reference mismatch")
                        checked += 1
                if pair[0] != pair[1]:
                    raise ValueError("version mismatch")
    print(f"{checked} reference comparisons passed, 18 equal physical pairs")


if __name__ == "__main__":
    main(*sys.argv[1:])
