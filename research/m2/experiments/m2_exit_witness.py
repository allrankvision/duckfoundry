"""Offline gate for the simulated seat witness. No physical torque evidence."""

from itertools import pairwise


def supported(feedback, observations, session, seq, now_ns, witness):
    """Use only the delivered prefix, including the exact sample being committed."""
    if not feedback or not observations or not session:
        return False
    try:
        end = next(i + 1 for i, f in enumerate(feedback) if f["seq"] == seq)
        rows = feedback[:end]
        paired = observations[:end]
        if len(paired) != end or rows[-1]["ns"] != now_ns:
            return False
        if any(
            f["source"] != "model"
            or w["source"] != "model"
            or f["session"] != session
            or w["session"] != session
            or f["seq"] != w["seq"]
            or f["epoch"] != w["epoch"]
            or f["epoch"] != rows[0]["epoch"]
            for f, w in zip(rows, paired, strict=True)
        ):
            return False
        if any(
            a["ns"] >= b["ns"] or (b["seq"] - a["seq"]) % 2**32 != 1
            for a, b in pairwise(rows)
        ):
            return False
        # The model publishes RESTORE, RELEASED, then IDLE throughout dwell.
        # A free-standing IDLE record cannot establish that a release occurred.
        release = next(i for i, f in enumerate(rows) if f["posture_status"] == 0x105)
        if not release or rows[release - 1]["posture_status"] != 0x109:
            return False
        if any(f["enabled"] is not False for f in rows[release - 1 :]) or any(
            f["posture_status"] != 0x100 for f in rows[release + 1 :]
        ):
            return False
        data = witness(rows, paired, session)
        fields = ("steady_seat_us", "unpowered_us", "off_violations")
        return (
            all(type(data[k]) is int for k in fields)
            and min(data["steady_seat_us"], data["unpowered_us"]) >= 3_000_000
            and data["off_violations"] == 0
            and data["first_bad"] is None
        )
    except (
        KeyError,
        TypeError,
        ValueError,
        StopIteration,
        ArithmeticError,
        IndexError,
    ):
        return False
