"""Sole geometry in bus order for offline review."""

import math


def sole_geometry(gravity, angles, chains):
    """Project both tread planes onto vertical. Geometry can veto, never certify load."""
    if (
        gravity is None
        or angles is None
        or len(gravity) != 3
        or len(angles) != 15
        or not all(math.isfinite(v) for v in (*gravity, *angles))
        or not 0.9 <= math.hypot(*gravity) <= 1.1
        or len(chains) != 2
    ):
        return None
    result = {}
    for side, chain in zip(("left", "right"), chains):
        up = [-v / math.hypot(*gravity) for v in gravity]
        height = 0.0
        for index, offset, rot in chain:
            height += sum(p * q for p, q in zip(up, offset))
            x, y, z = [sum(p * q for p, q in zip(up, column)) for column in rot]
            if index is not None:
                theta = math.radians(angles[index])
                c, s = math.cos(theta), math.sin(theta)
                x, y = c * x + s * y, -s * x + c * y
            up = [x, y, z]
        # Largest outward-facing tread facet of the fitted V2 sole mesh.
        normal = (x * 0.999 + y * 0.045) / math.hypot(0.999, 0.045)
        result[side] = {
            "tilt_deg": math.degrees(math.acos(max(-1.0, min(1.0, -normal)))),
            "center_below_trunk_mm": -1000 * height - 3.07 * normal,
        }
    gap = abs(
        result["left"]["center_below_trunk_mm"]
        - result["right"]["center_below_trunk_mm"]
    )
    # Conservative screening tolerances, not a pressure measurement.
    result.update(
        height_difference_mm=gap,
        flat_candidate=gap <= 4
        and max(result[k]["tilt_deg"] for k in ("left", "right")) <= 6,
        weight_support="unknown",
    )
    return result
