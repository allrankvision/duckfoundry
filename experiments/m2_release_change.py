"""Offline appearance change in the robot box and overlapping subregions."""
import numpy as np


def local_fraction(mask):
    h, w = mask.shape
    dy, dx = (h + 1)//2, (w + 1)//2
    return max(float(mask[y:y+dy, x:x+dx].mean())
               for y in (0, (h-dy)//2, h-dy)
               for x in (0, (w-dx)//2, w-dx))


def compare_release_images(samples, box):
    """Flag sustained appearance change in a manually identified robot region."""
    x0, y0, x1, y1 = box
    if not (0 <= x0 < x1 <= 1 and 0 <= y0 < y1 <= 1):
        raise ValueError("Expected normalized robot box x0 y0 x1 y1")
    before = [(row, gray) for row, gray in samples if row["latest_s"] < 0]
    if not before:
        return dict(status="missing_reference")
    ref_row, reference = before[-1]
    h, w = reference.shape
    robot = np.zeros((h, w), dtype=bool)
    robot[round(y0*h):round(y1*h), round(x0*w):round(x1*w)] = True
    if not robot.any() or robot.all():
        raise ValueError("Robot region must leave visible background")
    evidence, streak = [], []
    first = None
    for row, gray in samples:
        if row["earliest_s"] < 0 or row["latest_s"] > 3:
            continue
        delta = np.abs(gray.astype(np.int16) - reference)
        changed = delta >= 24
        inside, outside = float(changed[robot].mean()), float(changed[~robot].mean())
        peak = local_fraction(changed[round(y0*h):round(y1*h), round(x0*w):round(x1*w)])
        localized = outside <= .08 and inside - outside >= .08 and (
            (inside >= .20 and inside - outside >= .15) or peak >= .35)
        evidence.append(dict(**row, robot_fraction=inside, peak_fraction=peak, background_fraction=outside))
        if not localized or (streak and row["earliest_s"] - streak[-1]["earliest_s"] > .35):
            streak.clear()
        if localized:
            streak.append(row)
            if first is None and row["earliest_s"] - streak[0]["earliest_s"] >= .20:
                first = streak[0]
    if not evidence:
        return dict(status="missing_post_release")
    return dict(status="localized_change" if first else "no_confirmed_change", reference=ref_row,
                first_changed_frame=first, normalized_robot_box=box, samples=evidence)
