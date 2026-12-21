"""Synthetic boundaries and reconstructed yaw01 fields. No device or RPC."""

import hashlib
import json
import runpy
import struct
import tarfile
import unittest
from collections import Counter
from dataclasses import fields
from pathlib import Path

if __package__:
    from .m2_imu_extended import BootDecoder, Profile
else:
    from m2_imu_extended import BootDecoder, Profile

RUNS = Path(__file__).resolve().parents[1] / "runs"
YAW = RUNS / "m2-controller-20261218-onsite/yaw01"
WIRE = RUNS / "m2-goal-p0slot-20261221/source/python/wire.py"
TOKEN = b"offline-group-1"
V2, V3 = Profile.YAW01_V2, Profile.SYNTHETIC_V3


def decoder(profile):
    return BootDecoder(TOKEN, profile, profile.value[1])


def packet(
    version=2,
    *,
    flags=225,
    mask=32767,
    valid=0xF003,
    detail=b"",
    axes=None,
    sample=1000,
    age=5000,
):
    axes = axes or (0, 0, -(16384 if version == 2 else 4096), -32, 16, 64)
    return (
        struct.pack(
            "<4sBBH10I6h45f",
            b"DQS2",
            version,
            flags,
            mask,
            9,
            sample,
            (sample - age) % 2**32,
            17,
            18,
            19,
            20,
            21,
            22,
            23,
            *axes,
            *range(45),
        )
        + detail
        + struct.pack("<3H", valid, 1120, 65535)
    )


def counts(values, scale):
    values = [v * scale for v in values]
    if len(values) != 3 or any(abs(v - round(v)) > 1e-6 for v in values):
        raise ValueError("off-grid archive")
    return tuple(map(round, values))


class Extended(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with tarfile.open(YAW / "release.tar.gz") as archive:
            raw = archive.extractfile("./python/wire.py").read()
        if (
            WIRE.read_bytes() != raw
            or hashlib.sha256(raw).hexdigest()
            != "491168fe497ce11d569d0b5a7f333f2569e00c279ec51ef108c321a57acf965a"
        ):
            raise ValueError("decoder provenance changed")
        cls.wire = runpy.run_path(str(WIRE))

    def compare(self, obs, data):
        expected = self.wire["decode_state"](data)
        for key in [f.name for f in fields(expected)] + [
            "enabled",
            "imu_ok",
            "calibrating",
            "servo_debugging",
        ]:
            self.assertEqual(getattr(obs, key), getattr(expected, key), key)

    def test_archive_reconstruction(self):
        rows = json.loads((YAW / "trace.json").read_bytes())["rows"]
        self.assertEqual(len(rows), 4277)
        session = decoder(V2)
        warnings = Counter()
        for row in rows:
            self.assertEqual(row["kind"], "feedback")
            self.assertEqual(row["mask"], 32767)
            self.assertEqual(row["servo_errors"], [0] * 15)
            self.assertIn(row["posture_status"], range(256, 266))
            left, right = row["knee_load_raw"]
            flags = 224 | row["imu_ok"] | row["enabled"] << 1 | row["watchdog"] << 2
            valid = (
                0xF000
                | (row["posture_status"] - 256) << 8
                | (left is not None)
                | (right is not None) << 1
            )
            acc = counts(row["imu_acc_ms2"], 16384 / 9.8)
            gyro = counts(row["imu_gyro_dps"], 32)
            # Missing timing counters and velocities are placeholders, never evidence.
            data = self.wire["STATE"].pack(
                b"DQS2",
                2,
                flags,
                row["mask"],
                row["seq"],
                row["sample_us"],
                row["imu_us"],
                row["command_seq"],
                *([0] * 6),
                *acc,
                *gyro,
                *row["angles"],
                *([0] * 15),
                *row["targets"],
            )
            data += self.wire["KNEE_LOAD"].pack(valid, left or 0, right or 0)
            obs = session.decode(TOKEN, data)
            self.compare(obs, data)
            self.assertEqual((obs.acc_raw, obs.gyro_raw), (acc, gyro))
            self.assertEqual(obs.watchdog, row["watchdog"])
            self.assertEqual(obs.posture_status, row["posture_status"])
            self.assertEqual(obs.knee_load_raw, (left, right))
            warnings.update(obs.warnings)
        self.assertEqual(warnings, {"watchdog": 144})
        print("yaw01 reconstructed v2 frames", len(rows), "warnings", dict(warnings))

    def test_layouts(self):
        detail = struct.pack("<HH15s", 1, 2, bytes(range(15)))
        old, new = decoder(V2), decoder(V3)
        n = 0
        for tail in (b"", detail, detail + struct.pack("<H", 4)):
            for phase in range(10):
                for knee in range(4):
                    args = {"valid": 0xF000 | phase << 8 | knee, "detail": tail}
                    a, b = packet(2, **args), packet(3, **args)
                    x, y = old.decode(TOKEN, a), new.decode(TOKEN, b)
                    self.compare(x, a)
                    self.compare(y, a)  # matching v2 physical reference, never v3 input
                    self.assertEqual((x.wire, y.wire), (a, b))
                    self.assertEqual(
                        (x.version, x.lsb_per_g, y.version, y.lsb_per_g),
                        (2, 16384, 3, 4096),
                    )
                    self.assertEqual(x.acc_raw[2], 4 * y.acc_raw[2])
                    self.assertEqual(y.knee_words[1:], (1120, 65535))
                    self.assertEqual(x.warnings, y.warnings)
                    self.assertEqual("missing_knee" in y.warnings, knee != 3)
                    self.assertEqual("position" in y.warnings, len(tail) == 21)
                    if tail:
                        self.assertTrue(
                            {"checksum", "length", "servo_alarm"} <= set(y.warnings)
                        )
                    n += 1
        print("synthetic paired layouts", n)

    def test_fault_evidence(self):
        for profile in Profile:
            v = profile.value[0]
            d = decoder(profile)
            p = packet(
                v,
                flags=252,
                mask=32759,
                valid=0xF902,
                detail=bytes(19),
                axes=(-32768, 32767, 3, -4, 5, 6),
                age=20001,
            )
            r = d.decode(TOKEN, p)
            self.assertEqual(
                set(r.warnings),
                {
                    "imu_invalid",
                    "watchdog",
                    "exclusive_mode",
                    "missing_servo",
                    "missing_knee",
                    "rail",
                    "imu_age",
                },
            )
            self.assertEqual(r.knee_load_raw, (None, 65535))
            self.assertEqual(r.acc_raw, (-32768, 32767, 3))
            self.assertEqual(r.wire, p)
            self.assertEqual(
                d.decode(TOKEN, packet(v, axes=(0,) * 6)).warnings, ("zero_acc",)
            )
            self.assertFalse(d.decode(TOKEN, packet(v, age=20000)).warnings)
        self.assertEqual(
            decoder(V3).decode(TOKEN, packet(3, axes=(16384, 0, 0, 0, 0, 0))).acc[0],
            39.2,
        )

    def test_rejections(self):
        rejected = 0
        for profile in Profile:
            v = profile.value[0]
            p = packet(v)
            invalid = [
                None,
                bytearray(p),
                b"DQS1" + p[4:],
                packet(1),
                packet(4),
                packet(5 - v),
                packet(v, mask=32766),
                packet(v, mask=32759, detail=bytes(19)),
                packet(v, mask=32511, detail=bytes(19)),
                packet(v, mask=65535, detail=bytes(19)),
                p[:60] + struct.pack("<f", float("nan")) + p[64:],
                p[:236] + struct.pack("<f", float("inf")) + p[240:],
            ]
            invalid += [packet(v, detail=bytes(19)), packet(v, detail=b"X" + bytes(20))]
            invalid += [
                packet(v, valid=m)
                for m in (0xF004, 0xFA03, 0x7003, 0xB003, 0xD003, 0xE003)
            ]
            invalid += [packet(v, flags=225 ^ bit) for bit in (32, 64, 128)]
            invalid += [
                packet(
                    v, detail=bytes(i) + b"\x00\x80" + bytes(17 - i if i < 19 else 0)
                )
                for i in (0, 2, 19)
            ]
            invalid += [
                p[:n].ljust(n, b"\x00") for n in range(270) if n not in (246, 265, 267)
            ]
            for bad in invalid:
                d = decoder(profile)
                d.decode(TOKEN, p)
                with self.assertRaises(ValueError):
                    d.decode(TOKEN, bad)
                with self.assertRaisesRegex(ValueError, "quarantined"):
                    d.decode(TOKEN, p)
                rejected += 1
            with self.assertRaises(ValueError):
                decoder(profile).decode(b"other", p)
            with self.assertRaises(ValueError):
                BootDecoder(TOKEN, profile, 4096 if v == 2 else 16384)
            with self.assertRaises(ValueError):
                decoder(profile).decode(TOKEN, packet(5 - v))
        print("synthetic malformed or mixed frames rejected and latched", rejected)


if __name__ == "__main__":
    unittest.main()
