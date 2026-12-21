"""Separate pitch-hip and knee contributions to simulated low-speed friction."""

from m2_adaptive_review import ANKLES, Identified
from m2_contact_sensitivity import Variation
from m2_native_posture import POLICY_IDS
from m2_sysid import HIPS

GROUPS = {"hip": (12, 22), "knee": (13, 23)}
SCALES = {"quarter": 0.25, "half": 0.5, "three_quarters": 0.75}
ANKLE_MODES = ("nominal", "sliding", "zero")
SCOPES = ("both", "hip", "knee", "neither")


class SplitPeak(Variation):
    """Preserve the original passive law on axes excluded from the extra peak."""

    def __init__(self, peak, scope="both"):
        super().__init__(0, peak, conditional=True)
        self.select(scope)

    def select(self, scope, ankle="nominal"):
        if ankle not in (*ANKLE_MODES, *SCALES) or tuple(
            POLICY_IDS[i] for i in ANKLES
        ) != (14, 24):
            raise ValueError("ankle axis or mode")
        self.ankle = ankle
        if scope not in SCOPES or tuple(POLICY_IDS[i] for i in HIPS) != (
            12,
            13,
            22,
            23,
        ):
            raise ValueError("unexpected friction scope or axis order")
        self.scope = scope
        self.exclude = [i for i in HIPS if POLICY_IDS[i] not in GROUPS.get(scope, ())]

    def friction(self, velocity):
        result = self._legs(velocity)
        if self.ankle in SCALES:
            base = self.base[ANKLES] * self.unit
            result[ANKLES] = base + SCALES[self.ankle] * (result[ANKLES] - base)
        elif self.ankle != "nominal":
            # Negative control only. Keep inertia, damping and floor contact.
            result[ANKLES] = (
                self.base[ANKLES] * self.unit if self.ankle == "sliding" else 0.0
            )
        return result

    def _legs(self, velocity):
        if self.scope == "neither":
            return Identified.friction(self, velocity)
        full = super().friction(velocity)
        if self.scope != "both":
            base = Identified.friction(self, velocity)
            full[self.exclude] = base[self.exclude]
        return full
