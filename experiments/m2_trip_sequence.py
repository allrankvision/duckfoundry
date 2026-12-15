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
