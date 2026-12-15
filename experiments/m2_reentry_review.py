"""Post-hoc review of a time-bounded restart in a simulated release archive.

No transport or control interface. The release command, decoded samples and
receipt times must come from independently preserved streams of one session.
A match never proves support, firmware identity, actuator state or authorization.
"""

from dataclasses import dataclass
from statistics import median
from struct import pack
from zlib import crc32

MASK = (1 << 32) - 1


@dataclass(frozen=True, slots=True)
class Observation:
    seq: int
    sample_us: int
    imu_us: int
    received_ns: int
    phase: int
    command_seq: int
    health_passed: bool
    enabled: bool
    encoders: tuple[int, ...]
    repeated_values_identical: bool = False


@dataclass(frozen=True, slots=True)
class Window:
    source: int
    start: int
    end: int
    profile: int
    release_command: int
    checksum: int


def _u32(x):
    return type(x) is int and 0 <= x <= MASK


def _valid(q):
    return (
        type(q) is tuple
        and len(q) == 15
        and all(type(i) is int and 0 <= i <= 4095 for i in q)
    )


def _delta(now, then):
    return (now - then) & MASK


def review(history, claimed, *, previous_confirmation, profiles, next_tick_us):
    """Inspect restore through last idle, immediately before the next PREP.

    Phase numbers are decoded MCU phases. Clock rollover is permitted. The
    75 ms link-age check and pose, gravity and contact checks are separate.
    Profiles supply independently registered encoder tuples. The diagnostic
    requires this archive's uniquely distinguishable profile ranges.
    """
    if (
        not isinstance(claimed, Window)
        or not _u32(previous_confirmation)
        or not _u32(next_tick_us)
        or not all(
            _u32(i)
            for i in (
                claimed.source,
                claimed.start,
                claimed.end,
                claimed.profile,
                claimed.release_command,
                claimed.checksum,
            )
        )
    ):
        raise ValueError("invalid record")
    if (
        type(profiles) is not dict
        or set(profiles) != {1, 2}
        or not all(type(k) is int and _valid(v) for k, v in profiles.items())
        or max(abs(a - b) for a, b in zip(profiles[1], profiles[2], strict=True)) <= 22
    ):
        raise ValueError("overlapping or invalid reference")
    if not history or not all(isinstance(r, Observation) for r in history):
        raise ValueError("missing release")
    fresh = []
    transitions = []
    prev = None
    for r in history:
        if (
            r.health_passed is not True
            or r.enabled is not False
            or not _valid(r.encoders)
            or type(r.received_ns) is not int
            or r.received_ns < 0
            or not all(
                _u32(v) for v in (r.seq, r.sample_us, r.imu_us, r.command_seq, r.phase)
            )
            or _delta(r.sample_us, r.imu_us) >= 25_000
        ):
            raise ValueError("invalid observation")
        if not prev or prev.phase != r.phase:
            transitions.append(r.phase)
        if prev:
            again = prev.imu_us == r.imu_us
            if (
                _delta(r.seq, prev.seq) != 1
                or not 0 < _delta(r.sample_us, prev.sample_us) < 25_000
                or _delta(r.imu_us, prev.imu_us) >= 25_000
                or not 0 < r.received_ns - prev.received_ns < 75_000_000
                or (
                    again and (not fresh[-1] or r.repeated_values_identical is not True)
                )
            ):
                raise ValueError("discontinuous release")
        fresh.append(prev is None or prev.imu_us != r.imu_us)
        prev = r
    if (
        transitions != [9, 5, 0]
        or history[0].command_seq != previous_confirmation
        or claimed.release_command != previous_confirmation
    ):
        raise ValueError("incomplete confirmation")
    j = len(history) - 1 - _delta(history[-1].seq, claimed.source)
    if j < 70 or not fresh[j] or history[j].phase != 0:
        raise ValueError("missing source")
    origin = history[j]

    def spans(i, k, minimum):
        return (
            fresh[i]
            and fresh[k]
            and _delta(history[k].sample_us, history[i].sample_us) >= minimum
            and _delta(history[k].imu_us, history[i].imu_us) >= minimum
        )

    if (
        not spans(0, j, 3_000_000)
        or origin.received_ns - history[0].received_ns < 3_000_000_000
        or _delta(next_tick_us, origin.imu_us) >= 50_000
        or _delta(next_tick_us, history[-1].sample_us) >= 25_000
    ):
        raise ValueError("insufficient time or stale source")
    lower = max(0, len(history) - 96)
    a = next((i for i in range(j - 70, lower - 1, -1) if spans(i, j, 700_000)), None)
    if a is None or history[a].seq != claimed.start:
        raise ValueError("wrong window")
    b = next((i for i in range(a + 43, j + 1) if spans(a, i, 430_000)), None)
    if b is None or history[b].seq != claimed.end or claimed.profile not in profiles:
        raise ValueError("wrong estimate")
    ref = profiles[claimed.profile]
    axes = tuple(zip(*(r.encoders for r in history[a:]), strict=True))
    if any(
        max(axis) - min(axis) > 11 or any(abs(i - z) > 11 for i in axis)
        for z, axis in zip(ref, axes, strict=True)
    ):
        raise ValueError("out of bounds")
    q = tuple(round(median(axis[: b - a + 1])) for axis in axes)
    if crc32(pack("<15H", *q)) != claimed.checksum:
        raise ValueError("median mismatch")
    return {
        "observations": j - a + 1,
        "estimate_count": b - a + 1,
        "sample_span_us": _delta(origin.sample_us, history[0].sample_us),
        "source_age_us": _delta(next_tick_us, origin.imu_us),
        "hardware_clearance": False,
        "real_acceptance": False,
        "physical_load": None,
    }
