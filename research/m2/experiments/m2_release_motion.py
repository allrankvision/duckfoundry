"""Offline encoder excursions around recorded release flags, not torque evidence."""

from m2_settling import IDS, counts, require

MASK = 0xFFFFFFFF


def measure(rows, *, model):
    """One last enabled sample followed by the complete unpowered observation."""
    require(len(rows) >= 3, "missing release")
    require(type(model) is bool, "mode")
    positions, times = [], []
    for name in ("seq", "sample_us"):
        require(all(type(r[name]) is int and 0 <= r[name] <= MASK for r in rows), name)
    for i, row in enumerate(rows):
        require(row["enabled"] is (i == 0), "release edge")
        if i:
            phase = (265 if i == 1 else 261 if i == 2 else 256) if model else 265
            require(row["posture_status"] == phase, "wrong phase")
            require((row["seq"] - rows[i - 1]["seq"]) & MASK == 1, "sequence")
            step = (row["sample_us"] - rows[i - 1]["sample_us"]) & MASK
            require(0 < step <= 20000, "clock")
            times.append(times[-1] + step)
        else:
            times.append(0)
        positions.append(counts(row["angles"], 4095 / 360, len(IDS)))
    times = [t - times[1] for t in times]
    require(times[-1] >= 2_900_000, "short observation")
    metrics = {}
    late = [i for i, t in enumerate(times) if 700000 <= t <= 2900000]
    require(len(late) >= 2, "empty late window")
    for sid, q in zip(IDS, zip(*positions, strict=True), strict=True):
        # Convert the logged degree convention back to increasing encoder counts.
        displacement = [q[0] - v for v in q]
        peak = max(range(1, len(q)), key=lambda j: abs(displacement[j]))
        later = [q[i] for i in late]
        metrics[sid] = {
            "first_ticks": displacement[1],
            "final_ticks": displacement[-1],
            "peak_ticks": displacement[peak],
            "peak_us": times[peak],
            "off_span": max(q[1:]) - min(q[1:]),
            "late_span": max(later) - min(later),
        }
    return {
        "off_seq": rows[1]["seq"],
        "end_us": times[-1],
        "axes": metrics,
        "source": "model" if model else "history",
        "hardware_clearance": False,
    }
