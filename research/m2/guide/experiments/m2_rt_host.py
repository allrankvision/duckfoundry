"""Timing for one DISARM-only experiment. Never refresh or replay a computed target."""

import threading
import time


class IdleClock:
    # At 100Hz use one source per two MCU ticks. Keep slot identities when Linux
    # stalls. Only unpowered packets with targets taken from that frame exist.
    def __init__(self, controller, *, extended=False):
        self.c = controller
        self.event = threading.Event()
        self.slot = None
        self.next_ns = 0
        self.skipped = 0
        self.sends = 0
        self.error = None
        self.max_wait = 0
        self.max_age = 0
        self.max_notify = 0
        self.max_gap = 0
        self.last_begin = None
        self.longest_inference = 0
        self.longest_step = 0
        self.steps = 0
        self.obsolete = 0
        self.first = None
        self.last = None
        self.worst = None
        self.shortest_gap = None
        if extended:
            self.profile = "rt02"
            self.boot_collect = None
            self.late_starts = []
            self.late_total = 0
            self.last_compute = 0
            self.affinity = None

    def observe_step(self, fb, started, elapsed):
        # Same controller lock; count shadow-policy work separately.
        if not 3000 <= fb.seq < 183000:
            return
        self.steps += 1
        if hasattr(self, "last_compute"):
            self.last_compute = round(elapsed * 1e9)
        duration = time.monotonic_ns() - round(started * 1e9)
        self.longest_step = max(self.longest_step, duration)
        self.longest_inference = max(self.longest_inference, round(elapsed * 1e9))
        if self.c.feedback is not None and self.c.feedback.seq != fb.seq:
            self.obsolete += 1
        if self.worst is None or duration > self.worst[0]:
            self.worst = [
                duration,
                fb.seq,
                self.c.feedback.seq if self.c.feedback else None,
                round(elapsed * 1e9),
            ]

    def late(self, fb, missed, delay, wall, cpu, warm, compute):
        if not fb or not 3000 <= fb.seq < 183000:
            return
        self.late_total += missed
        if len(self.late_starts) < 128:
            self.late_starts.append([fb.seq, missed, delay, wall, cpu, warm, compute])

    def ready(self, now):
        c = self.c
        f = c.feedback
        if (
            c.mode != "shadow"
            or c.arm_pending
            or f is None
            or f.enabled
            or c.stop_event.is_set()
        ):
            return None
        if self.slot is not None and f.seq // 2 <= self.slot:
            return None
        if not 0 <= now - round(c.rx_time * 1e9) < 75_000_000:
            return None
        return f

    def dispatch(self, requested):
        c = self.c
        with c.lock:
            now = time.monotonic_ns()
            fb = self.ready(now)
            if fb is None:
                return 0
            if now < self.next_ns:
                return self.next_ns - now
            slot = fb.seq // 2
            # Never shorten the old intent's age by changing its input.
            # This pulse has no policy target and is independently sourced.
            c._send_motion_locked(fb, 0, fb.targets)
            end = time.monotonic_ns()
            if 1500 <= slot < 91500:
                self.max_wait = max(self.max_wait, now - requested)
                self.max_age = max(self.max_age, now - round(c.rx_time * 1e9))
                self.max_notify = max(self.max_notify, end - now)
                if self.first is None:
                    self.first = slot
                if self.last is not None:
                    self.skipped += slot - self.last - 1
                    dt = now - self.last_begin
                    self.max_gap = max(self.max_gap, dt)
                    if self.shortest_gap is None or dt < self.shortest_gap:
                        self.shortest_gap = dt
                self.last_begin = now
                self.last = slot
                self.sends += 1
            self.slot = slot
            self.next_ns = now + 14_000_000
            return 0

    def worker(self):
        try:
            while not self.c.stop_event.is_set():
                if not self.event.wait(0.1):
                    continue
                self.event.clear()
                wait = self.dispatch(time.monotonic_ns())
                while wait and not self.c.stop_event.wait(wait / 1e9):
                    wait = self.dispatch(time.monotonic_ns())
        except Exception as exc:  # noqa: BLE001 - fail closed and expose the worker error
            self.error = type(exc).__name__

    def start(self):
        with self.c.lock:
            if hasattr(self.c, "_m2_idle_clock"):
                raise RuntimeError("already active")
            self.c._m2_idle_clock = self
            self.thread = threading.Thread(
                target=self.worker, daemon=True, name="m2-disarm"
            )
            self.thread.start()

    def stats(self):
        with self.c.lock:
            return {
                k: v
                for k, v in vars(self).items()
                if k not in ("thread", "event", "c", "slot", "next_ns", "last_begin")
            }


def rt_words(controller):
    # Dedicated post-window read. No polling of counters while measuring.
    deadline = time.monotonic() + 15

    def read(i):
        with controller.lock:
            fb = controller.feedback
            if (
                controller.mode != "shadow"
                or controller.arm_pending
                or not fb
                or fb.enabled
                or not 0 <= time.monotonic() - controller.rx_time < 0.075
            ):
                raise RuntimeError("not fresh or not idle")
        if time.monotonic() >= deadline:
            raise TimeoutError
        return controller.bridge.call("duck_m2_read", 135 + i, timeout=0.2)

    first = [read(i) for i in range(142)]
    if first[0] != 0x4D325131 or first != [read(i) for i in range(142)]:
        raise ValueError("invalid M2Q1")
    return first
