"""Check an isolated M2 test-bus fault window. No controller or device access.

The first row is a caller-marked event. It can precede fault recognition.
Rows project the fixture counters. Reads count requests, never successful
replies. "enabled" is the software request, not independent torque evidence.
"""

COLUMNS = (
    "seq",
    "slot_us",
    "phase",
    "enabled",
    "mask",
    "error_bits",
    "fault",
    "torque_reads",
    "gain_writes",
)
MAXIMA = (2**32 - 1, 2**32 - 1, 9, 1, 32767, 255, 2**32 - 1, 2**32 - 1, 2**32 - 1)


def review(rows):
    """Inspect the candidate's two sweeps and gain restore after a marked event."""
    if not rows:
        raise ValueError("Missing event")
    previous = None
    stop = None
    reads = writes = 0
    incomplete = alarms = 0
    for index, row in enumerate(rows):
        if (
            not isinstance(row, (tuple, list))
            or len(row) != len(COLUMNS)
            or any(
                type(value) is not int or not 0 <= value <= maximum
                for value, maximum in zip(row, MAXIMA)
            )
        ):
            raise ValueError("Invalid event row")
        seq, slot, phase, enabled, mask, errors, fault, count, gains = row
        if previous is not None:
            if (seq - previous[0]) % 2**32 != 1 or (
                slot - previous[1]
            ) % 2**32 != 10_000:
                raise ValueError("Discontinuous 100 Hz model window")
            dr = (count - previous[7]) % 2**32
            dw = (gains - previous[8]) % 2**32
            if dr or dw:
                if stop is None or (dr, dw) != ((1, 0) if reads < 30 else (0, 1)):
                    raise ValueError("Unexpected recovery order")
                reads += dr
                writes += dw
                if writes > 14:
                    raise ValueError("Extra gain write")
        if phase == 8:
            if not fault or enabled:
                raise ValueError("Inconsistent fault state")
            if stop is None:
                stop, cause = index, fault
            if fault != cause:
                raise ValueError("Fault changed")
        elif (
            stop is not None
            or fault
            or phase not in (1, 2, 3, 4, 7)
            or enabled != (phase != 7)
        ):
            raise ValueError("Unexpected transition")
        if previous is not None and not previous[3] and enabled:
            raise ValueError("Enabled after event")
        alarms += bool(errors & 2)
        incomplete += mask != 32767
        previous = row
    if stop is None:
        raise ValueError("No latched fault")
    return {
        "enabled_at_event": bool(rows[0][3]),
        "slots_to_fault": stop,
        "bit1_rows": alarms,
        "incomplete_masks": incomplete,
        "post_fault_read_requests": reads,
        "post_fault_gain_writes": writes,
        "full_counter_sequence": (reads, writes) == (30, 14),
        "physical_release_confirmed": False,
        "hardware_clearance": False,
        "real_acceptance": False,
    }


REPEAT_COLUMNS = (
    "relative_slot",
    "count",
    "phase",
    "simulated_power",
    "session_fault",
    "reference_healthy",
    "reference_ready",
    "old_repeat_flag",
    "revised_repeat_flag",
)


def review_repeat(spans, slots):
    """Count repeat indications inconsistent with the local restart reference.

    Each run starts at a zero-based slot and includes its starting slot.
    A clear result cannot establish admission, support or physical release.
    The command has already been applied at the first marked reply.
    """
    if type(slots) is not int or slots <= 0 or not spans:
        raise ValueError("Missing replay duration")
    seen = old = revised = powered_later = 0
    first_trip = None
    for row in spans:
        if (
            not isinstance(row, (tuple, list))
            or len(row) != len(REPEAT_COLUMNS)
            or any(type(value) is not int for value in row)
            or any(value not in (0, 1) for value in row[3:])
            or not 0 <= row[2] <= 9
        ):
            raise ValueError("Invalid repeat record")
        start, n, phase, power, fault, healthy, ready, before, after = row
        if start != seen or n <= 0 or start + n > slots:
            raise ValueError("Discontinuous repeat record")
        if ready and not healthy:
            raise ValueError("Invalid local reference state")
        if fault and first_trip is None:
            first_trip = start
        if phase != 0 or power or fault or not (healthy and ready):
            old += before * n
            revised += after * n
        powered_later += power * (n - int(start == 0))
        seen += n
    if seen != slots:
        raise ValueError("Truncated repeat record")
    return {
        "first_fault_slot": first_trip,
        "old_conflict_slots": old,
        "revised_conflict_slots": revised,
        "powered_slots_after_mark": powered_later,
        "physical_release_confirmed": False,
        "hardware_clearance": False,
        "real_acceptance": False,
    }
