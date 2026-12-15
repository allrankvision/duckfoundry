"""Offline bounds for a fixed-axis sole model and separate load witnesses.

No kinematic transforms, calibration, actuator targets or device access. None of
these retrospective tests can establish support for a physical trial.
"""

from math import acos, cos, degrees, hypot, isfinite, radians, ulp


def _number(value, high):
    if type(value) not in (int, float) or not 0 <= value <= high:
        raise ValueError("Expected a number in range")
    try:
        result = float(value)
    except OverflowError as error:
        raise ValueError("Unrepresentable number") from error
    if not isfinite(result):
        raise ValueError("Expected a finite number")
    return result


def _cosine(value):
    if type(value) not in (int, float) or not -1 <= value <= 1:
        raise ValueError("Expected a direction cosine")
    return float(value)


def _review(**fields):
    return {**fields, "hardware_clearance": False, "real_acceptance": False}


def single_axis(cosines, limit_deg):
    """Bound sole tilt over a full turn with all other geometry held fixed.

    Supply model projections onto the upward direction at three virtual
    quarter-turn samples, starting at the observed pose. Reflecting the axis
    sign leaves the bound unchanged. The bound ignores joint travel limits.
    """
    if type(cosines) not in (list, tuple) or len(cosines) != 3:
        raise ValueError("Expected three projections")
    p, q, r = map(_cosine, cosines)
    limit = _number(limit_deg, 180)
    # p(t) = c + a*cos(t) + b*sin(t) by rotation about a fixed axis.
    c = (p + r) / 2
    radius = hypot((p - r) / 2, q - c)
    # Permit only floating-point roundoff beyond the unit sphere.
    tol = 32 * ulp(1.0)
    if abs(c) + radius > 1 + tol:
        raise ValueError("Inconsistent fixed-axis projections")
    peak = min(1.0, c + radius)
    return _review(
        lower_bound_deg=degrees(acos(peak)),
        excluded_by_bound=peak + tol < cos(radians(limit)),
        independent_load=None,
    )


def half_step(nominal_deg, edges_deg, limit_deg):
    """Compare the center and two model samples half a count to either side.

    Report the three sampled values only. No calibration or statistical error
    interval is implied. The two edges can be supplied in either order.
    """
    if type(edges_deg) not in (list, tuple) or len(edges_deg) != 2:
        raise ValueError("Expected both half-count edges")
    center = _number(nominal_deg, 180)
    limit = _number(limit_deg, 180)
    samples = [center, *(_number(v, 180) for v in edges_deg)]
    return _review(
        sampled_min_deg=min(samples),
        sampled_max_deg=max(samples),
        nominal_above_limit=center > limit,
        classification_changes=min(samples) <= limit < max(samples),
        independent_load=None,
    )


def model_contrast(total, minimum_fraction, *, no_screen_hit, first_hits):
    """Count independent model load failures at the first low-pose screen hit.

    Each hit stores the largest normalized screen metric over the interval
    and the two whole-foot fractions of model weight on the last sample.
    Positive values require independently confirmed foot contact. Explicit
    zero means measured absence. A missing witness cannot count as a miss.
    """
    if (
        type(total) is not int
        or total < 0
        or type(first_hits) not in (list, tuple)
        or type(no_screen_hit) is not int
        or no_screen_hit < 0
        or len(first_hits) + no_screen_hit != total
    ):
        raise ValueError("Inconsistent model coverage")
    minimum = _number(minimum_fraction, 1)
    if minimum <= 0:
        raise ValueError("Expected a positive minimum")
    failed = 0
    smallest = None
    for pair in first_hits:
        if type(pair) not in (list, tuple) or len(pair) != 3:
            raise ValueError("Expected a screen metric and two measured fractions")
        _number(pair[0], 1)
        a, b = (_number(x, float("inf")) for x in pair[1:])
        combined = a + b
        if not isfinite(combined):
            raise ValueError("Unrepresentable load sum")
        if min(a, b) == 0 or combined < minimum:
            failed += 1
        if smallest is None or combined < smallest:
            smallest = combined
    return _review(
        source="model",
        screen_hits=len(first_hits),
        no_screen_hit=total - len(first_hits),
        insufficient_at_first_hit=failed,
        lowest_first_fraction=smallest,
    )
