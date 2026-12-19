"""Offline timing of a single simulated restart proposal. No device I/O.

All times use one unwrapped simulation clock in microseconds. The clock can
exclude a handoff, never establish the state of the servos or authorize motion.
"""

from dataclasses import dataclass

MAX_AGE_US = 75_000


@dataclass(frozen=True)
class ProposalClock:
    sample_us: int
    imu_lag_us: int
    receipt_us: int
    compute_us: int
    return_us: int

    def __post_init__(self):
        values = (
            self.sample_us,
            self.imu_lag_us,
            self.receipt_us,
            self.compute_us,
            self.return_us,
        )
        if (
            any(type(v) is not int or v < 0 for v in values)
            or self.receipt_us < self.sample_us
        ):
            raise ValueError("invalid simulation timing")

    @property
    def completed_us(self):
        return self.receipt_us + self.compute_us

    @property
    def delivered_us(self):
        return self.completed_us + self.return_us

    @property
    def expires_us(self):
        # The source IMU measurement may predate the encoder sample.
        return self.sample_us + MAX_AGE_US - self.imu_lag_us

    def stage(self, now_us):
        if type(now_us) is not int or now_us < self.sample_us:
            raise ValueError("invalid evaluation clock")
        if now_us >= self.expires_us:
            return "expired"
        if now_us < self.receipt_us:
            return "upstream"
        if now_us < self.completed_us:
            return "processing"
        if now_us < self.delivered_us:
            return "downstream"
        return "delivered"

    def audit(self, now_us, local_guard_receipts_us):
        """Count guards invisible at host completion, even if later delivered.

        These are receipt times of local feedback sampled after this proposal
        and through the decision. They do not certify that all guards ran.
        """
        stage = self.stage(now_us)
        previous = self.receipt_us
        unseen = 0
        for stamp in local_guard_receipts_us:
            if type(stamp) is not int or stamp <= previous:
                raise ValueError("nonmonotonic receipt")
            previous = stamp
            if stamp > self.completed_us:
                unseen += 1
        return {
            "stage": stage,
            "remaining_us": self.expires_us - now_us,
            "unseen_at_host_completion": unseen,
            "hardware_clearance": False,
        }
