"""Offline, single-producer DISARM clock only. Never patch a running controller.

The controller lock protects source selection and bookkeeping. One fence
admission spans both lock sections AND the unlocked write. A competing sender
is an error, not a queue. No reconnect, recovery, policy or motor path.
"""

import threading
import time

from m2_host_timing import PINS, change, method, require
from m2_shadow_load import checked


def derive(cockpit, encode, hold_s, *, bind_source=False):
    source = checked(cockpit, PINS["rt02"][1]).decode()
    body = method(source, "IdleClock", "dispatch")
    body = change(
        body, "def dispatch(self,requested):", "def admitted(self,requested):"
    )
    body = change(
        body,
        "            c._send_motion_locked(fb,0,fb.targets)\n            end=time.monotonic_ns()",
        """            if c.bridge_recovery is not None or not fb.sample_us:
                raise ValueError("ambiguous shadow source")
            source_rx=round(c.rx_time*1e9)
            generation=c.generation
            bridge=c.bridge
            seq=(c.seq+1)&0xffffffff
            packet=encode(seq,fb.sample_us,0,fb.targets)
            c.seq=seq
        bridge.notify('duck_command',packet)
        end=time.monotonic_ns()
        with c.lock:
            if (c.generation!=generation or c.seq!=seq or c.bridge is not bridge
                or c.bridge_recovery is not None or c.mode!='shadow' or c.arm_pending
                or c.feedback is None or c.feedback.enabled):
                raise ValueError("controller changed during DISARM")
            c.sent+=1
            returned=end/1e9
            if c._command_tx_at is None or returned-c._command_tx_at>=hold_s:
                c._command_tx_since=returned
            c._command_tx_at=returned
            self.last_return_age_ns=end-source_rx""",
    )
    body = change(body, "now-round(c.rx_time*1e9)", "now-source_rx")
    if bind_source:
        body = change(
            body,
            "            c.seq=seq\n        bridge.notify('duck_command',packet)",
            """            bound=bridge.bind(fb)
            if bound is None:return 0
        if not bound(packet):return 0
        with c.lock:
            if (c.seq+1)&0xffffffff!=seq:
                raise ValueError("unexpected concurrent sequence change")
            c.seq=seq""",
        )
    scope = {"time": time, "encode": encode, "hold_s": hold_s}
    exec(compile(body, "<offline single DISARM>", "exec"), scope)  # noqa: S102 - pinned source
    return scope["admitted"]


class SplitIdle:
    """Install on a private simulation clock before the first dispatch."""

    def __init__(self, timer, admitted):
        self.timer = timer
        self.admitted = admitted
        self.busy = threading.Lock()
        self.failed = False

    def dispatch(self, requested):
        c = self.timer.c
        require(not c.lock._is_owned(), "nested controller lock")
        require(self.busy.acquire(False), "overlapping idle dispatch")
        try:
            require(not self.failed, "previous idle failure")
            try:
                return c._m2_fence.send(self.admitted, self.timer, requested)
            except c._m2_stopping:
                return 0
            except BaseException:
                self.failed = True
                c.stop_event.set()
                raise
        finally:
            self.busy.release()
