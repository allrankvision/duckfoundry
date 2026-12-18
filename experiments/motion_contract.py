"""Offline motion request validator. No live endpoints, trajectories or device I/O.

The caller provides a validated capability profile, one owner session and
timestamps already mapped to the executor's monotonic clock. Only a measured
completion can release a pending action. Never connect this prototype to torque.
"""

import math
from dataclasses import dataclass
from types import MappingProxyType

VERSION = "motion/v1-preview"
STARTS = {
    "stand": {"seated"},
    "crouch": {"standing"},
    "hold": {"seated", "standing"},
    "step": {"standing"},
    "turn": {"standing"},
    "velocity": {"standing"},
}
MOBILE = frozenset({"step", "turn", "velocity"})
ZERO = (0.0, 0.0, 0.0)


def finite3(values):
    return (
        type(values) is tuple
        and len(values) == 3
        and all(
            type(v) in (float, int) and abs(v) <= 1e100 and math.isfinite(v)
            for v in values
        )
    )


@dataclass(frozen=True)
class Request:
    session: str
    seq: int
    issued_ms: int
    valid_ms: int
    action: str
    # Body frame. Displacement (m, m, rad) or velocity (m/s, m/s, rad/s).
    vector: tuple[float, float, float] = ZERO
    version: str = VERSION


class Preview:
    """One in-memory owner. Construct a fresh session ID after every reconnect."""

    def __init__(self, session, limits, max_valid_ms):
        if (
            type(session) is not str
            or not session
            or type(max_valid_ms) is not int
            or max_valid_ms <= 0
        ):
            raise ValueError("invalid session or timeout")
        if set(limits) - set(STARTS) - {"stop"} or (
            MOBILE.intersection(limits) and "stop" not in limits
        ):
            raise ValueError("unknown action or missing controlled stop")
        for name, values in limits.items():
            if not finite3(values) or min(values) < 0:
                raise ValueError("invalid limits")
            x, y, yaw = values
            if (
                (name not in MOBILE and values != ZERO)
                or (name == "turn" and (x or y or not yaw))
                or (name == "step" and (yaw or not (x or y)))
                or (name == "velocity" and values == ZERO)
            ):
                raise ValueError("invalid action axes")
        self.session = session
        self.limits = MappingProxyType(dict(limits))
        self.max_valid_ms = max_valid_ms
        self.last_seq = self.clock = -1
        self.active_seq = None
        self.active = None
        self.expires = None

    def tick(self, now_ms):
        if type(now_ms) is not int or now_ms < 0 or now_ms < self.clock:
            raise ValueError("clock")
        self.clock = now_ms
        if self.expires is not None and now_ms >= self.expires:
            self.active = "stop"
            self.expires = None
        return self.active

    def submit(self, req, *, observed, now_ms):
        self.tick(now_ms)
        if req.version != VERSION or req.session != self.session:
            raise ValueError("protocol or owner")
        if type(req.seq) is not int or req.seq <= self.last_seq:
            raise ValueError("non-increasing sequence")
        if (
            type(req.issued_ms) is not int
            or type(req.valid_ms) is not int
            or not 0 < req.valid_ms <= self.max_valid_ms
            or not 0 <= req.issued_ms <= now_ms < req.issued_ms + req.valid_ms
        ):
            raise ValueError("stale or future request")
        # A rejected action cannot start later just because the posture changed.
        self.last_seq = req.seq
        name = req.action
        if type(name) is not str or name not in self.limits:
            raise ValueError("unsupported")
        if not finite3(req.vector) or any(
            abs(v) > limit
            for v, limit in zip(req.vector, self.limits[name], strict=True)
        ):
            raise ValueError("unsupported axis or range")
        if name == "stop":
            if self.active not in MOBILE and self.active != "stop":
                raise ValueError("no locomotion to stop")
        else:
            if name in MOBILE and req.vector == ZERO:
                raise ValueError("use explicit stop")
            renewing = name == "velocity" and self.active == "velocity"
            if self.active is not None and not renewing:
                raise ValueError("busy")
            if type(observed) is not str or observed not in (
                {"standing", "moving"} if renewing else STARTS[name]
            ):
                raise ValueError("precondition")
        self.start_pose = observed
        self.active_seq = req.seq
        self.active = name
        self.expires = req.issued_ms + req.valid_ms if name == "velocity" else None
        return name

    def complete(self, *, seq, observed, now_ms):
        """Adapter has independently verified the settled terminal observation."""
        self.tick(now_ms)
        if (
            type(seq) is not int
            or seq != self.active_seq
            or self.active in (None, "velocity")
        ):
            raise ValueError("wrong completion")
        expected = {
            "stand": {"standing"},
            "crouch": {"seated"},
            "hold": {self.start_pose},
            "stop": {"standing"},
            "turn": {"standing"},
            "step": {"standing"},
        }
        if type(observed) is not str or observed not in expected[self.active]:
            raise ValueError("unconfirmed terminal state")
        self.active = None
        self.expires = None
