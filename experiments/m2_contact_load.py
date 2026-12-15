"""Per-foot MuJoCo witness diagnostics. Never feed solver labels into control."""

from math import fsum, isfinite

POINT_THRESHOLD_N = 0.05


def _force(x):
    if type(x) not in (int, float) or not 0 <= x < float("inf"):
        raise ValueError("Expected a finite nonnegative normal force")
    return float(x)


def foot_load(points_n, weight_n):
    """Use the same contact points for the flag and qualified force.

    An empty point list represents a measured absence in a complete solver
    frame. Missing data must never be supplied as an empty list. Keep the raw
    sum for force balance, even when no point qualifies for support.
    """
    weight = _force(weight_n)
    if not weight or type(points_n) not in (list, tuple):
        raise ValueError("Missing contact points or invalid model weight")
    try:
        values = [_force(x) for x in points_n]
        qualified = [x for x in values if x > POINT_THRESHOLD_N]
        total, load = fsum(values), fsum(qualified)
        fraction = total / weight
        if not isfinite(fraction):
            raise ValueError("Unrepresentable load fraction")
    except OverflowError as exc:
        raise ValueError("Unrepresentable load") from exc
    return {
        "source": "model",
        "points": len(values),
        "peak_N": max(values, default=0.0),
        "qualifying_points": len(qualified),
        "contact": bool(qualified),
        "raw_N": total,
        "raw_fraction": fraction,
        "qualified_N": load,
        "qualified_fraction": load / weight,
        "subthreshold_only": total > 0 and not qualified,
        "hardware_clearance": False,
        "real_acceptance": False,
    }


def floor_loads(points_by_geom, left, right, weight_n):
    """Audit one complete simulated floor manifold, including non-foot forces."""
    if type(points_by_geom) is not dict or left == right:
        raise ValueError("Invalid geometry map")
    if left not in points_by_geom or right not in points_by_geom:
        raise ValueError("Both feet require explicit point lists")
    loads = {k: foot_load(v, weight_n) for k, v in points_by_geom.items()}
    both = loads[left]["contact"] and loads[right]["contact"]
    other = any(v["raw_N"] > 0 for k, v in loads.items() if k not in (left, right))
    return {
        "left": loads[left],
        "right": loads[right],
        "both_contact": both,
        "other_floor_load": other,
        "foot_only": both and not other,
        "hardware_clearance": False,
        "real_acceptance": False,
    }
