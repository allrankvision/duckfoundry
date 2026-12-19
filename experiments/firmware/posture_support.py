"""Classify one synchronized observation on a level surface. Unknowns give no credit."""
from dataclasses import dataclass
from math import isfinite


@dataclass(frozen=True)
class SupportObservation:
    both_feet: bool
    feet_only: bool
    external_support_absent: bool
    ground_weight_fraction: float
    trunk_m: float
    vertical_speed_m_s: float
    upright_head: bool

    def classify(self, stand_height_m, seat_height_m):
        values = (self.ground_weight_fraction, self.trunk_m, self.vertical_speed_m_s,
                  stand_height_m, seat_height_m)
        if (any(type(v) not in (int, float) or not isfinite(v) for v in values)
                or not 0 < seat_height_m < stand_height_m or self.trunk_m <= 0
                or self.external_support_absent is not True or self.both_feet is not True
                or self.ground_weight_fraction < .9):
            return False, False
        standing = (self.feet_only is True and self.upright_head is True
                    and self.trunk_m >= .9 * stand_height_m)
        seated = abs(self.trunk_m-seat_height_m) <= .015 and abs(self.vertical_speed_m_s) <= .05
        return standing, seated
