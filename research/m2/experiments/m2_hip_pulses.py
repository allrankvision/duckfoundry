"""Offline single-frame hip targets. Time zero is a sample, not wire time."""

from math import hypot, isfinite

from m2_settling import counts, require


def hip_pulses(rows):
    """Inspect one uninterrupted hold. The next row reports this tick's goal."""
    require(bool(rows), "empty hold")
    q = []
    speed = []
    for i, r in enumerate(rows):
        require(
            r["posture_status"] == 258
            and r["enabled"]
            and r["imu_ok"]
            and r["mask"] == 32767
            and not r["watchdog"]
            and r["servo_errors"] == [0] * 15,
            "invalid hold",
        )
        require(0 <= r["sample_us"] - r["imu_us"] <= 20000, "stale IMU")
        if i:
            p = rows[i - 1]
            require(
                r["seq"] == p["seq"] + 1
                and r["epoch"] == p["epoch"]
                and 0 < r["sample_us"] - p["sample_us"] <= 20000
                and 0 < r["imu_us"] - p["imu_us"] <= 20000,
                "discontinuous hold",
            )
        w = r["gyro_corrected"]
        require(len(w) == 3 and all(map(isfinite, w)), "invalid gyro")
        speed.append(hypot(*w))
        goal = counts(r["targets"], 4095 / 360, 15)
        q.append((goal[2], goal[7]))
    result = []
    for i in range(len(rows) - 2):
        d = q[i + 1][0] - q[i][0]
        if abs(d) != 2 or q[i + 1][1] - q[i][1] != -d or q[i + 2] != q[i]:
            continue
        t = rows[i]["sample_us"]
        require(
            rows[0]["imu_us"] <= t - 100000 and rows[-1]["imu_us"] >= t + 100000,
            "incomplete pulse window",
        )

        def peak(lo, hi, t=t):
            j = max(
                (j for j, r in enumerate(rows) if lo < r["imu_us"] - t <= hi),
                key=speed.__getitem__,
            )
            return {
                "seq": rows[j]["seq"],
                "us": rows[j]["imu_us"] - t,
                "dps": speed[j],
                "xyz": rows[j]["gyro_corrected"],
            }

        result.append(
            {
                "seq": rows[i]["seq"],
                "delta12": d,
                "pre": peak(-100000, 0),
                "post": peak(0, 100000),
            }
        )
    return result
