"""Offline duration diagnostics for recorded low posture observations.

One instance per trusted acquisition stream. A caller supplies the kinematic
screen result separately for each joint sample. Receipt time cannot bound
one-way transport. No support, arming, or real-world acceptance is inferred.
"""

from collections import deque
from math import hypot, isfinite

MASK = (1 << 32) - 1
WINDOW_US = 200_000
GAP_US = 25_000


def _u32(value):
    return type(value) is int and 0 <= value <= MASK


def _vector(v, n):
    return (
        type(v) in (tuple, list)
        and len(v) == n
        and all(type(x) in (int, float) and isfinite(x) for x in v)
    )


def _delta(a, b):
    return (a - b) & MASK


class AlignmentTiming:
    """Require a complete time interval on MCU, IMU and host clocks.

    Checks exact feedback sequence, explicit health and a constant phase.
    Identical successive IMU stamps are allowed once per fresh observation,
    only with unchanged inertial values. A repeat cannot close the interval.
    """

    def __init__(self, *, phase, enabled):
        if not _u32(phase) or type(enabled) is not bool:
            raise ValueError("Expected phase and enable state")
        self.phase = phase
        self.enabled = enabled
        self._window = deque(maxlen=64)
        self._repeated = False

    def _fail(self, reason):
        self._window.clear()
        self._repeated = False
        return self._result(reason, False, 0, 0)

    def _result(self, reason, repeated, duration, unique):
        return {
            "reason": reason,
            "reused_imu": repeated,
            "duration_us": duration,
            "distinct_imu": unique,
            "observations": len(self._window),
            "timing_only": reason == "covered",
            "load": None,
            "transport_bound_us": None,
            "hardware_clearance": False,
            "real_acceptance": False,
        }

    @staticmethod
    def _span(a, b):
        return min(_delta(b[2], a[2]), _delta(b[3], a[3]), (b[4] - a[4]) // 1000)

    def observe(self, row, *, screened):
        if screened is not True:
            return self._fail("screen")
        try:
            return self._observe(row)
        except (KeyError, ValueError, IndexError, TypeError, ArithmeticError):
            return self._fail("invalid")

    def _observe(self, r):
        if type(r) is not dict or r["kind"] != "feedback":
            return self._fail("invalid")
        e, q, t, u, ns = (r[k] for k in ("epoch", "seq", "sample_us", "imu_us", "ns"))
        if (
            not all(_u32(v) for v in (e, q, t, u))
            or type(ns) is not int
            or ns < 0
            or _delta(t, u) >= GAP_US
        ):
            return self._fail("clock")
        if (
            not _u32(r["posture_status"])
            or r["posture_status"] != self.phase
            or r["enabled"] is not self.enabled
            or r["watchdog"] is not False
            or r["imu_ok"] is not True
            or not _u32(r["mask"])
            or r["mask"] != 32767
            or type(r["servo_errors"]) not in (tuple, list)
            or len(r["servo_errors"]) != 15
            or any(type(x) is not int or x for x in r["servo_errors"])
        ):
            return self._fail("health")
        g, w, a = r["fused_gravity"], r["gyro_corrected"], r["angles"]
        if (
            not _vector(a, 15)
            or not _vector(g, 3)
            or not _vector(w, 3)
            or not 0.9 <= hypot(*g) <= 1.1
            or any(abs(x) > 181 for x in a)
        ):
            return self._fail("sensor")
        record = (e, q, t, u, ns, tuple(g), tuple(w))
        repeated = False
        if self._window:
            prev = self._window[-1]
            if (
                e != prev[0]
                or _delta(q, prev[1]) != 1
                or not 0 < _delta(t, prev[2]) < GAP_US
                or _delta(u, prev[3]) >= GAP_US
                or not 0 < ns - prev[4] < GAP_US * 1000
            ):
                return self._fail("gap")
            repeated = prev[3] == u
            if repeated and (self._repeated or prev[5:] != record[5:]):
                return self._fail("imu")
        self._repeated = repeated
        self._window.append(record)
        # Retain the frame spanning the beginning of the interval.
        while (
            len(self._window) > 1 and self._span(self._window[1], record) >= WINDOW_US
        ):
            self._window.popleft()
        duration = self._span(self._window[0], record)
        distinct = len({r[3] for r in self._window})
        if repeated:
            return self._result("repeated", True, duration, distinct)
        return self._result(
            "covered" if duration >= WINDOW_US else "short", False, duration, distinct
        )
