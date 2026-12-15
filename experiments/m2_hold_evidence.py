"""Check timing consistency of archived stand-to-descent summaries. No I/O."""

MINIMUM_MS = 10_000


def review(row):
    """Compare reported durations. These aggregates cannot prove physical support."""
    if type(row) is not dict:
        raise ValueError("Expected one event summary")
    result = row["result"]
    sent, entered, host, observed, owner = values = tuple(
        row[k]
        for k in (
            "first_lower_sent_ms",
            "descent_ms",
            "streak_when_entered_ms",
            "evidence_at_descent_ms",
            "owner_change_ms",
        )
    )
    if any(v is not None and (type(v) is not int or v < 0) for v in values):
        raise ValueError("Expected nonnegative integer milliseconds or null")
    errors = []
    if result in ("source_age", "canceled_no_descent"):
        if any(v is not None for v in values):
            errors.append("activity_or_credit_on_stop")
        if result == "canceled_no_descent" and row["cancel"] != "accepted":
            errors.append("no_cancel_ack")
    elif result in ("descent", "restoring_after_seat"):
        if None in values:
            errors.append("missing_transition_evidence")
        else:
            if sent < MINIMUM_MS:
                errors.append("early_request")
            if sent > entered or max(observed, host) > entered:
                errors.append("time_order")
            if host < MINIMUM_MS:
                errors.append("short_host_streak")
            if observed < MINIMUM_MS:
                errors.append("short_observed_streak")
            if owner <= entered:
                errors.append("early_owner_change")
        if row["cancel"] == "accepted":
            errors.append("canceled_but_descended")
        if row["scenario"] == "supervised_loss" and row["confirm_retry"] != "accepted":
            errors.append("missing_new_confirmation")
    else:
        raise ValueError("Unsupported result")
    return {
        "timing_errors": errors,
        "physical_support_verified": False,
        "hardware_clearance": False,
        "real_acceptance": False,
    }
