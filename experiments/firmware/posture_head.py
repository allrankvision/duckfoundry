"""Gravity-relative head inclination from XGO neck and head encoder feedback."""

import math


def head_tilt_deg(gravity, angles):
    from posture_head_geometry import HEAD_CHAIN, HEAD_UP

    if gravity is None or angles is None or len(gravity) != 3 or len(angles) != 15:
        return None
    if not all(math.isfinite(x) for x in gravity) or math.hypot(*gravity) < 0.9:
        return None
    x, y, z = HEAD_UP
    for index, rotation in reversed(HEAD_CHAIN):
        if not math.isfinite(angles[index]):
            return None
        angle = math.radians(angles[index])
        c, s = math.cos(angle), math.sin(angle)
        x, y = c * x - s * y, s * x + c * y
        x, y, z = (row[0] * x + row[1] * y + row[2] * z for row in rotation)
    cosine = -sum(a * b for a, b in zip(gravity, (x, y, z))) / math.hypot(*gravity)
    return math.degrees(math.acos(max(-1.0, min(1.0, cosine))))
