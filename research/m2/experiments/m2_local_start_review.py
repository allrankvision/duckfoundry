"""Offline comparison only. No device path or independent start authority."""

from math import hypot, isfinite


def filter_request(stand, phase, delivered, local):
    """Veto idle requests using the simulated local IMU up to decision time.

    The usual controller still receives only its delayed packet. The model
    assumes an independent tap at acquisition, before simulated transport.
    Never replace the feedback or mask a fault once startup is in progress.
    """
    if phase != "idle":
        return stand
    if stand is not True:
        return False
    try:
        start = delivered["sample_us"]
        now = delivered["ns"] // 1000
        if (type(start) is not int or type(delivered["ns"]) is not int
                or start < 0 or now * 1000 != delivered["ns"]
                or now - start not in (0, 10000, 20000)
                or len(local) != 1 + (now - start) // 10000
                or local[0] != delivered or not delivered["session"]):
            return False
        for j, row in enumerate(local):
            stamp = start + 10000 * j
            if (any(type(row[key]) is not int or row[key] < 0
                    for key in ("epoch", "seq", "sample_us", "imu_us"))
                    or row["source"] != "model" or row["kind"] != "feedback"
                    or row["session"] != delivered["session"]
                    or row["epoch"] != delivered["epoch"]
                    or row["seq"] != delivered["seq"] + j
                    or row["sample_us"] != stamp or row["imu_us"] != stamp
                    or row["imu_ok"] is not True or row["enabled"] is not False):
                return False
            rate = row["gyro_corrected"]
            if (len(rate) != 3 or any(type(v) not in (int, float) or not isfinite(v)
                                      for v in rate) or hypot(*rate) > 2):
                return False
    except (KeyError, IndexError, TypeError, OverflowError):
        return False
    return stand


def sampled_veto(now_us, readings, *, project):
    """Model-only additional veto. True blocks an idle request, never grants one.

    readings: two (acquisition_us, xyz_deg_per_sec) pairs in model time.
    The first simulated output is 8 ms after the request. Compare a direct
    check with a linear trend, refusing extrapolation beyond one interval.
    No later observation or actual output is used in the prediction.
    """
    try:
        (a, u), (b, v) = readings
        if (type(project) is not bool or type(now_us) is not int
                or type(a) is not int or type(b) is not int
                or not 0 <= a < b <= now_us or now_us - b >= 10000):
            return True
        for rate in (u, v):
            if (len(rate) != 3 or any(type(x) not in (float, int) or not isfinite(x)
                                      for x in rate) or hypot(*rate) > 2):
                return True
        if not project:
            return False
        horizon = now_us - b + 8000
        if horizon > b - a:
            return True
        estimate = [y + (y - x) * horizon / (b - a) for x, y in zip(u, v)]
        return not hypot(*estimate) <= 2
    except (ValueError, TypeError, OverflowError):
        return True


def publication_schedule(pairs, ticks, *, wait_for_frame):
    """Offline 10 ms grid relative to first MCU frame, in microseconds.

    Model availability at IMU timestamp (optimistic) or frame publication.
    Repeated observations keep their acquisition time. Require contiguous
    input checked by caller, with less than half a counter cycle per gap.
    """
    if type(wait_for_frame) is not bool or type(ticks) is not int or ticks < 1:
        raise ValueError("invalid clock settings")
    span = 1 << 32
    elapsed = 0
    previous = None
    events = []
    for sample, imu in pairs:
        if any(type(t) is not int or not 0 <= t < span for t in (sample, imu)):
            raise ValueError("expected uint32 microseconds")
        if previous is not None:
            delta = (sample - previous) % span
            if not 0 < delta < span // 2:
                raise ValueError("ambiguous frame order")
            elapsed += delta
        previous = sample
        age = (sample - imu) % span
        stamp = elapsed - age
        if age >= span // 2 or (events and stamp < events[-1][1]):
            raise ValueError("future or reversed IMU time")
        events.append((elapsed if wait_for_frame else stamp, stamp))
    if not events or elapsed < (ticks - 1) * 10000:
        raise ValueError("trace does not cover requested grid")
    result = []
    index = 0
    for now in range(0, ticks * 10000, 10000):
        while index + 1 < len(events) and events[index + 1][0] <= now:
            index += 1
        result.append(events[index][1])
    return result
