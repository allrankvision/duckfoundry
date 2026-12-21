"""Offline M2 yaw01 DQS2 analysis only. V3 extension is a synthetic hypothesis.

One decoder per independently identified boot. Never dispatch this result to a
controller. A parseable frame can carry faults. No seq/clock continuity proof.
"""

import math
import struct
from dataclasses import dataclass
from enum import Enum

STATE = struct.Struct("<4sBBH10I6h45f")
DETAIL = struct.Struct("<HH15s")
KNEES = struct.Struct("<HHH")
ALL = 0x7FFF


class Profile(Enum):
    YAW01_V2 = (2, 16384)
    SYNTHETIC_V3 = (3, 4096)


@dataclass(frozen=True)
class Observation:
    boot: bytes
    profile: Profile
    wire: bytes
    flags: int
    mask: int
    seq: int
    sample_us: int
    imu_us: int
    command_seq: int
    command_age_us: int
    period_us: int
    work_us: int
    overruns: int
    report_drops: int
    invalid_commands: int
    acc_raw: tuple
    gyro_raw: tuple
    angles: tuple
    velocities: tuple
    targets: tuple
    bad_checksum_mask: int
    unexpected_length_mask: int
    servo_errors: bytes
    invalid_position_mask: int
    knee_words: tuple

    @property
    def version(self):
        return self.profile.value[0]

    @property
    def lsb_per_g(self):
        return self.profile.value[1]

    @property
    def acc(self):
        return tuple(v * 9.8 / self.lsb_per_g for v in self.acc_raw)

    @property
    def gyro(self):
        return tuple(v / 32 for v in self.gyro_raw)

    @property
    def knee_load_raw(self):
        valid, left, right = self.knee_words
        return left if valid & 1 else None, right if valid & 2 else None

    @property
    def posture_status(self):
        return 0x100 | ((self.knee_words[0] >> 8) & 15)

    imu_ok = property(lambda self: bool(self.flags & 1))
    enabled = property(lambda self: bool(self.flags & 2))
    watchdog = property(lambda self: bool(self.flags & 4))
    calibrating = property(lambda self: bool(self.flags & 8))
    servo_debugging = property(lambda self: bool(self.flags & 16))
    stand_trial = property(lambda self: bool(self.knee_words[0] & 0x8000))
    weight_transfer = property(lambda self: bool(self.knee_words[0] & 0x4000))
    measured_trial = property(lambda self: bool(self.knee_words[0] & 0x2000))

    @property
    def warnings(self):
        # Single-frame annotations, not authorization or a replacement for host checks.
        checks = {
            "imu_invalid": not self.imu_ok,
            "imu_age": (self.sample_us - self.imu_us) % 2**32 > 20000,
            "zero_acc": not any(self.acc_raw),
            "rail": any(v in (-32768, 32767) for v in self.acc_raw + self.gyro_raw),
            "watchdog": self.watchdog,
            "exclusive_mode": self.calibrating or self.servo_debugging,
            "missing_servo": self.mask != ALL,
            "missing_knee": None in self.knee_load_raw,
            "servo_alarm": any(self.servo_errors),
            "checksum": self.bad_checksum_mask,
            "length": self.unexpected_length_mask,
            "position": self.invalid_position_mask,
        }
        return tuple(reason for reason, active in checks.items() if active)


class BootDecoder:
    def __init__(self, boot: bytes, profile: Profile, driver_lsb_per_g: int):
        if type(boot) is not bytes or not any(boot):
            raise ValueError("external boot identifier required")
        if (
            not isinstance(profile, Profile)
            or type(driver_lsb_per_g) is not int
            or driver_lsb_per_g != profile.value[1]
        ):
            raise ValueError("profile/driver disagreement")
        self._boot = boot
        self._profile = profile
        self._failed = False

    def decode(self, boot: bytes, data: bytes) -> Observation:
        if self._failed:
            raise ValueError("quarantined boot stream")
        self._failed = True
        if type(boot) is not bytes or boot != self._boot:
            raise ValueError("boot mismatch")
        if type(data) is not bytes or len(data) not in (246, 265, 267):
            raise ValueError("unexpected M2 frame layout")
        x = STATE.unpack_from(data)
        magic, version, flags, mask = x[:4]
        if (
            magic != b"DQS2"
            or version != self._profile.value[0]
            or flags & 0xE0 != 0xE0
        ):
            raise ValueError("wrong version or missing M2 capabilities")
        if not all(map(math.isfinite, x[20:])):
            raise ValueError("nonfinite servo data")
        knees = KNEES.unpack_from(data, len(data) - KNEES.size)
        valid = knees[0]
        if valid & 0xF0FC != 0xF000 or ((valid >> 8) & 15) > 9:
            raise ValueError("unexpected M2 capabilities or phase")
        if (valid & 1 and not mask & 8) or (valid & 2 and not mask & 256):
            raise ValueError("knee validity contradicts servo mask")
        checksum = length = position = 0
        errors = bytes(15)
        if len(data) == 246:
            if mask != ALL:
                raise ValueError("missing reply detail")
        else:
            checksum, length, errors = DETAIL.unpack_from(data, STATE.size)
            if len(data) == 267:
                (position,) = struct.unpack_from("<H", data, STATE.size + DETAIL.size)
                if not position:
                    raise ValueError("position detail without invalid position")
            if mask == ALL and not (checksum or length or position or any(errors)):
                raise ValueError("empty reply detail on complete feedback")
        if (mask | checksum | length | position) & ~ALL:
            raise ValueError("invalid servo mask")
        result = Observation(
            boot,
            self._profile,
            data,
            *x[2:14],
            x[14:17],
            x[17:20],
            x[20:35],
            x[35:50],
            x[50:],
            checksum,
            length,
            errors,
            position,
            knees,
        )
        self._failed = False
        return result
