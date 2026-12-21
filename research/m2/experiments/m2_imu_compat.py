"""Offline extraction of clean, stock DQS2 IMU samples. No control or replay output."""
from dataclasses import dataclass
import math
import struct

_STATE = struct.Struct("<4sBBH10I6h45f")


@dataclass(frozen=True)
class Sample:
    version: int
    flags: int
    seq: int
    sample_us: int
    imu_us: int
    lsb_per_g: int
    acc_raw: tuple
    gyro_raw: tuple
    acc_ms2: tuple
    gyro_dps: tuple


def decode(data: bytes, *, expected_version: int) -> Sample:
    """Pin version from external provenance. Body axes are already mapped by the MCU.

    Keep the M2 local 20 ms age limit. This checks one frame only, without
    establishing sequence continuity, authenticity or suitability for control.
    """
    if type(expected_version) is not int or expected_version not in (2, 3):
        raise ValueError("unknown source version")
    if not isinstance(data, bytes) or len(data) not in (240, 259, 261):
        raise ValueError("unsupported stock layout")
    fields = _STATE.unpack_from(data)
    magic, version, flags, mask, seq, sample, imu = fields[:7]
    if (magic, version) != (b"DQS2", expected_version) or flags & ~0x1F:
        raise ValueError("unexpected identity or extensions")
    if mask != 0x7FFF or any(data[_STATE.size:]):
        raise ValueError("missing or abnormal servo feedback")
    if not all(map(math.isfinite, fields[20:])):
        raise ValueError("nonfinite feedback")
    if not flags & 1 or (sample - imu) % (1 << 32) > 20000:
        raise ValueError("invalid or stale IMU")
    acc, gyro = fields[14:17], fields[17:20]
    if not any(acc):
        raise ValueError("undefined gravity direction")
    # A negated INT16_MIN can wrap back to INT16_MIN on the MCU.
    if any(v in (-32768, 32767) for v in acc + gyro):
        raise ValueError("possible clipping or sign overflow")
    scale = 16384 if version == 2 else 4096
    return Sample(version, flags, seq, sample, imu, scale, acc, gyro,
                  tuple(v * 9.8 / scale for v in acc), tuple(v / 32 for v in gyro))
