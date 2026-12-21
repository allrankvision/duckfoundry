"""Offline control-progress diagnostic, not an actuator or power interface.

Single outstanding probe per distinct run. Issue and arrival times use the
observer's monotonic clock. Completion proves only that the memory fixture
returned after that probe was issued. No clock sync with the worker required.
"""


class Progress:
    def __init__(self, run, now_ns, budget_ns):
        if (
            type(run) is not int
            or run <= 0
            or type(now_ns) is not int
            or now_ns < 0
            or type(budget_ns) is not int
            or budget_ns <= 0
        ):
            raise ValueError("invalid probe configuration")
        self.run = run
        self.budget_ns = budget_ns
        self.now = now_ns
        self.due = now_ns + budget_ns
        self.sent = None
        self.serial = 0
        self.fault = None
        self.detected = None

    def _fail(self, reason):
        if self.fault is None:
            self.fault = reason
            self.detected = self.now

    def check(self, now):
        if type(now) is not int or now < self.now:
            self._fail("clock")
        else:
            self.now = now
            if now >= self.due:
                self._fail("expired")
        return self.fault is None

    def issue(self, now):
        if not self.check(now):
            return None
        if self.sent is not None:
            self._fail("overlap")
            return None
        self.serial += 1
        self.sent = now
        return self.run, self.serial

    def complete(self, now, run, serial, ok):
        # Expiry wins ties even if a matching reply is waiting in the pipe.
        if not self.check(now):
            return False
        if (
            self.sent is None
            or type(run) is not int
            or type(serial) is not int
            or (run, serial) != (self.run, self.serial)
        ):
            self._fail("unmatched")
        elif ok is not True:
            self._fail("worker")
        else:
            self.due = self.sent + self.budget_ns
            self.sent = None
        return self.fault is None

    def report(self):
        return {
            "fault": self.fault,
            "detected_ns": self.detected,
            "deadline_ns": self.due,
            "physical_release_verified": False,
            "independent_stop_verified": False,
            "hardware_clearance": False,
        }


class SourceProgress(Progress):
    """Offline comparison for clocks with bounded relative rates.

    Worker timestamps must be unwrapped in one session. Each checked_ns is
    sampled after receiving this challenge, before sending its reply. Subtract
    elapsed worker time from the original budget at issue, never at receipt.
    This is a diagnostic deadline, not evidence of any physical stop.
    """

    def __init__(self, run, now_ns, budget_ns, *, slow_ppm=0):
        # Minimum observer ticks per million worker ticks, over every
        # interval. This is a relative bound, not either oscillator's spec.
        if type(slow_ppm) is not int or not 0 <= slow_ppm < 1_000_000:
            raise ValueError("relative rate bound")
        super().__init__(run, now_ns, budget_ns)
        self.minimum_rate = 1_000_000 - slow_ppm
        self.source = self.checked = None
        self.due = now_ns + self._interval(budget_ns)

    def _interval(self, remaining):
        return remaining * self.minimum_rate // 1_000_000

    def complete(self, now, run, serial, ok, *, source_ns=None, checked_ns=None):
        previous, issued = self.due, self.sent
        if not super().complete(now, run, serial, ok):
            return False
        if (
            type(source_ns) is not int
            or type(checked_ns) is not int
            or not 0 <= source_ns <= checked_ns
            or (self.checked is not None and checked_ns < self.checked)
            or (self.source is not None and source_ns < self.source)
        ):
            self.due = previous
            self._fail("source_clock")
            return False
        remaining = self.budget_ns - (checked_ns - source_ns)
        self.due = issued + self._interval(remaining)
        if self.source == source_ns:
            self.due = min(previous, self.due)
        self.source, self.checked = source_ns, checked_ns
        return self.check(now)
