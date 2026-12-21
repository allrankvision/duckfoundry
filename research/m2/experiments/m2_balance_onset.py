"""First balancing eligibility in one recorded hold, never a motion command."""

from numbers import Integral


def first_eligible(seq, sample_us, imu_us, other_still, flat):
    """Return a frame index or None. Requires contiguous, fresh, unwrapped data.

    Keep the historical rate, height and head checks in other_still. Swapping
    flat alone is a timing sensitivity test, not closed-loop simulation.
    """
    start = result = previous = None
    for i, (n, t, u, ok, level) in enumerate(
        zip(seq, sample_us, imu_us, other_still, flat, strict=True)
    ):
        if not all(isinstance(x, Integral) and type(x) is not bool and x >= 0
                   for x in (n, t, u)):
            raise ValueError("invalid frame or clock")
        n, t, u = int(n), int(t), int(u)
        if previous is not None:
            p, a, b = previous
            if n != p + 1 or t <= a or u <= b:
                raise ValueError("noncontiguous or stale hold")
        previous = n, t, u
        if type(ok) is not bool or type(level) is not bool:
            raise ValueError("expected boolean gates")
        if not (ok and level):
            start = None
        elif start is None:
            start = t, u
        elif result is None and min(t - start[0], u - start[1]) >= 300_000:
            result = i
    if previous is None:
        raise ValueError("empty hold")
    return result
