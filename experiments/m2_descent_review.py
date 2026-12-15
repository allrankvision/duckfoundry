"""Review a compressed, 50 Hz model request stream. No actuator interface.

Slot zero is the first HOLD report. The stream ends at the first observed
descent or the end of the comparison interval. A standing indication is
only a host claim. This module cannot verify balance or physical support.
"""

COLUMNS = ("first_slot", "count", "lower_requested", "standing_indicated")
STEP_US = 20_000


def review(spans, count, start_lower):
    """Reconstruct intent at the end of the window and detect contradictions."""
    if type(count) is not int or count <= 0 or type(start_lower) is not bool:
        raise ValueError("Invalid observation boundary")
    cursor = 0
    last_request = standing_since = None
    for row in spans:
        if (
            not isinstance(row, (tuple, list))
            or len(row) != len(COLUMNS)
            or any(type(x) is not int for x in row)
        ):
            raise ValueError("Invalid request row")
        start, length, demand, standing = row
        if start != cursor or length <= 0 or start + length > count:
            raise ValueError("Discontinuous request stream")
        if demand not in (0, 1) or standing not in (0, 1):
            raise ValueError("Nonbinary request")
        cursor += length
        if demand:
            last_request = cursor - 1
        if not standing:
            standing_since = None
        elif standing_since is None:
            standing_since = start
    if cursor != count:
        raise ValueError("Truncated observation")
    duration = (count - 1) * STEP_US
    age = None if last_request is None else (count - 1 - last_request) * STEP_US
    stable = 0 if standing_since is None else (count - 1 - standing_since) * STEP_US
    return {
        "hold_us": duration,
        "last_request_age_us": age,
        "standing_signal_us": stable,
        "descent_without_current_request": start_lower and age != 0,
        "descent_before_minimum_hold": start_lower and duration < 10_000_000,
        "descent_without_half_second_signal": start_lower and stable < 500_000,
        "physical_support_verified": False,
        "hardware_clearance": False,
        "real_acceptance": False,
    }
