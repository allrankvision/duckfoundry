"""Diagnostic for one continuous MuJoCo rise window, never motion clearance.

Supply absolute 2 ms integration ticks and contact-qualified fractions of model
weight (zero for missing contact). At each tick use a fresh forward solution
on a copy of the state, before the next actuator update. Cached step forces
and positions may refer to different times. The 10 ms acquisition grid starts
at tick zero and must match the independently archived model observations.
"""

from math import isfinite


def _fractions(pair):
    left, right = pair
    if any(type(x) not in (int, float) or not isfinite(x) or x < 0 for x in pair):
        raise ValueError("invalid model foot load")
    total = left + right
    if not isfinite(total):
        raise ValueError("invalid total load")
    return total, left > 0 and right > 0 and total >= 0.9


def compare_window(samples, acquired, *, first_tick, last_tick):
    """Compare five offsets of the acquisition grid without averaging dips.

    samples contains (tick, left, right). acquired maps absolute feedback
    sequence numbers to (left, right). Bounds are inclusive. A missing tick
    invalidates the comparison, even if the 10 ms trace has no gaps.
    """
    if (
        type(first_tick) is not int
        or type(last_tick) is not int
        or first_tick < 0
        or last_tick - first_tick < 4
    ):
        raise ValueError("need at least five consecutive model ticks")
    minima = [None] * 5
    counts = [0] * 5
    first_bad = None
    expected = first_tick
    for tick, left, right in samples:
        if type(tick) is not int or tick != expected or tick > last_tick:
            raise ValueError("nonconsecutive model tick")
        expected += 1
        total, bearing = _fractions((left, right))
        seq, offset = divmod(tick, 5)
        if offset == 0:
            if seq not in acquired:
                raise ValueError("missing acquisition")
            ref = acquired[seq]
            _, reference_bearing = _fractions(ref)
            if (
                reference_bearing != bearing
                or max(abs(ref[0] - left), abs(ref[1] - right)) > 1e-8
            ):
                raise ValueError("acquisition disagrees with model snapshot")
        if minima[offset] is None or total < minima[offset]:
            minima[offset] = total
        if not bearing:
            counts[offset] += 1
            if first_bad is None:
                first_bad = {"time_us": tick * 2000, "left": left, "right": right}
    if expected != last_tick + 1:
        raise ValueError("incomplete rise window")
    return {
        "offset_us": [0, 2000, 4000, 6000, 8000],
        "minimum_fraction": minima,
        "unsupported_ticks": counts,
        "first_bad": first_bad,
        "missed_by_acquisition": counts[0] == 0 and first_bad is not None,
        "hardware_clearance": False,
    }


def review_five_rises(score, windows, acquired):
    """Add a veto to a model score without modifying the archived review.

    Each window supplies (first_tick, last_tick, samples) in absolute model
    time. Bounds must come from the observer, independent of sample losses.
    Never repair a failed score or grant clearance from contact data.
    """
    if score.get("source") != "model" or score.get("hardware_clearance") is not False:
        raise ValueError("expected offline model score")
    if len(score["cycles"]) != 5:
        raise ValueError("expected five scored cycles")
    reports = []
    previous = -1
    windows = list(windows)
    if len(windows) != 5:
        raise ValueError("expected five rise windows")
    for cycle, (first, last, samples) in zip(score["cycles"], windows, strict=True):
        if type(first) is not int or first <= previous:
            raise ValueError("unordered or overlapping rise windows")
        start, off = cycle["start_seq"], cycle["off_seq"]
        if (type(start) is not int or type(off) is not int or type(last) is not int
                or not 0 <= start * 5 <= first <= last < off * 5):
            raise ValueError("rise outside scored cycle")
        reports.append(compare_window(samples, acquired, first_tick=first, last_tick=last))
        previous = last
    result = dict(score, blockers=list(score["blockers"]), rise_audits=reports)
    if any(r["first_bad"] is not None for r in reports):
        result["blockers"].append("dense_rise_support")
    if result["blockers"]:
        result["free_model_candidate"] = result["meets_numeric_criteria"] = False
    return result


def review_transfer_coverage(score, windows, acquired, *, rise_phases, first_transfer_tick):
    """Require every loaded tick through the last RISE sample in each cycle.

    Supply inclusive phase bounds from the 10 ms status stream, independent
    of the 2 ms load records. A window may also include the entire interval
    through the first following status. Only the first lift may start on the trunk.
    Its transfer tick must come from the observer's first height crossing.
    On repeat lifts the seated release already established foot support.
    """
    windows = list(windows)
    phases = list(rise_phases)
    if len(phases) != 5 or len(windows) != 5 or len(score["cycles"]) != 5:
        raise ValueError("expected five complete rise phases")
    if type(first_transfer_tick) is not int:
        raise ValueError("missing initial transfer")
    for i, ((begin, end), (first, last, _), cycle) in enumerate(
        zip(phases, windows, score["cycles"], strict=True)
    ):
        if (type(begin) is not int or type(end) is not int
                or type(cycle["start_seq"]) is not int or type(cycle["off_seq"]) is not int
                or not cycle["start_seq"] < begin < end < cycle["off_seq"]):
            raise ValueError("invalid rise phase")
        required = first_transfer_tick if i == 0 else begin * 5
        if (not begin * 5 <= required <= end * 5 or first != required
                or last not in (end * 5, (end + 1) * 5)):
            raise ValueError("incomplete loaded rise")
    result = review_five_rises(score, windows, acquired)
    result["loaded_rise_ticks"] = [[a, b] for a, b, _ in windows]
    return result
