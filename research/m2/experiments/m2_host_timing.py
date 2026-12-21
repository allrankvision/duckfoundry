"""M2H1 and M2H2: offline timing hooks for archived DISARM communication.

Only compile the selected, pinned methods into a caller's in-memory fixture.
Never import an application, supply endpoints, or run the archived launcher.
RX and TX share the original controller RLock. The post-release stamp can be
later than another thread's acquisition; it is an upper bound, not lock order.
"""

import ast
import hashlib
import os
import struct
import tempfile
import threading
import time
from collections import namedtuple
from contextlib import contextmanager
from functools import lru_cache
from pathlib import Path

PINS = {
    "rt01": (
        "bfed16982a7edd3a36bdaf272e1219c4344e9d3559073be71b6153e08d2bdc82",
        "9046e35b80143ff295a0a9a1dffae896a611f15b5b02b2aff9515d68f0482db0",
    ),
    "rt02": (
        "424f63fde2d544ac50ce6f9c7f28b40b2af57593438b19d045fe01a40e6c0ffa",
        "eb1a0b81cd48c48b450e55e698ede9c553599b10443a17fc397ccba38a85f7b2",
    ),
}
HEAD = struct.Struct("<4sIII")
ROW = struct.Struct("<8I10Q")
# Opt-in M2H2 adds one mandatory footer. The boundary counts slots already
# reserved under the same lock, including a writer still packing after unlock.
FOOT = struct.Struct("<3I7Q")
Stop = namedtuple(
    "Stop", "boundary epoch command requested signalled acquired begin end low returned"
)
AFTER_STOP = 2
Event = namedtuple(
    "Event",
    "ordinal kind outcome epoch source sample_us command unsafe "
    "requested attempt acquired point begin end release_lo release_hi rx_ns gate",
)
RX, TX = 1, 2
IGNORED, PUBLISHED, REJECTED, DEFERRED, SENT, FAILED = range(6)
MASK = 0xFFFFFFFF
FINISH_SEQ = 183350


class ReadoutSignal(threading.Event):
    """One offline trial. Ordinary waiters still observe only cancellation."""

    def __init__(self):
        super().__init__()
        self._readout = threading.Event()

    def set(self):
        # Close ordinary admission and wake stop waiters first. Never take
        # the controller lock or wait for the diagnostic thread here.
        super().set()
        self._readout.set()

    def sent_finish(self):
        # The reader may not have started waiting yet. Keep the wake latched.
        if not self._readout.is_set():
            self._readout.set()

    def wait_readout(self, timeout):
        return self._readout.wait(timeout)


def require(valid, name):
    if not valid:
        raise ValueError(name)


class FeedbackWindow:
    """Prove freshness during a frozen read using the controller lock.

    The new sample is only available after publication. Its age, however,
    starts at the earlier RX stamp. A later recovery cannot fill a gap.
    """

    def __init__(self, rx_ns):
        self.rx_ns = rx_ns
        self.gap = None

    def observe(self, rx_ns, available_ns):
        if self.gap is None and not (
            self.rx_ns <= rx_ns <= available_ns < self.rx_ns + 75_000_000
        ):
            self.gap = (self.rx_ns, rx_ns, available_ns)
        self.rx_ns = rx_ns


class Trace:
    """Reserve under the controller lock, fill one private slot after unlock.

    One instance per isolated trial. Seal after producers have stopped. A hole,
    nested acquisition, overflow or exceptional exit invalidates the batch.
    """

    def __init__(self, lock, capacity=4096, ns=time.monotonic_ns, *, owner=None):
        require(type(capacity) is int and 0 < capacity <= 524288, "trace capacity")
        self._owner = owner
        self.lock, self.ns, self.capacity = lock, ns, capacity
        self.data = bytearray(HEAD.size + capacity * ROW.size)
        self.count = self.lost = 0
        self._guard = threading.Lock()
        self._active = 0
        self._failed = False
        self._snapshot = None
        self._shutdown = None
        # RX and reader checks enter with the controller lock held. The RPC
        # failure path takes only this lock. Never acquire another lock here.
        self._window_guard = threading.Lock()
        self.read_window = None
        self.read_finished = False

    def check_read_window(self, rx, now):
        """Called under the controller lock from the first to the final check."""
        stamp = round(rx * 1e9)
        available = round(now * 1e9)
        with self._window_guard:
            if self.read_finished:
                raise RuntimeError("read window already closed")
            if self.read_window is None:
                self.read_window = FeedbackWindow(stamp)
            self.read_window.observe(stamp, available)
            if self.read_window.gap is not None:
                raise RuntimeError("feedback gap during readout")

    def publish_read_feedback(self, rx_ns, available_ns):
        with self._window_guard:
            if not self.read_finished and self.read_window is not None:
                self.read_window.observe(rx_ns, available_ns)

    def finish_read_window(self):
        """Freeze diagnostics even when an RPC failed outside the controller lock."""
        with self._window_guard:
            self.read_finished = True

    def expect_stop(self):
        """Opt in before starting producers, only for a pinned shadow session."""
        c = self._owner
        with self._guard:
            require(
                c is not None
                and c.lock is self.lock
                and c.mode == "shadow"
                and not c.arm_pending
                and not c.stop_event.is_set()
                and not self.count
                and not self._active
                and self._snapshot is None
                and self._shutdown is None,
                "invalid stop binding",
            )
            self._shutdown = _Shutdown(c)
            return self._shutdown

    @contextmanager
    def visit(self, controller, kind, requested):
        # Include waiters AND the pack after release. Never hold _guard while
        # waiting for the controller lock, running callbacks or doing file I/O.
        with self._guard:
            require(self._snapshot is None, "trace already sealed")
            if controller.lock is not self.lock or (
                self._owner is not None and controller is not self._owner
            ):
                self._failed = True
                raise ValueError("wrong trace producer")
            self._active += 1
        try:
            with _Visit(self, controller, kind, requested) as mark:
                yield mark
        except BaseException:
            with self._guard:
                self._failed = True
            raise
        finally:
            with self._guard:
                self._active -= 1

    def seal(self):
        """Call after joining producers. A racing visit must finish or fail."""
        with self._guard:
            require(not self._active, "trace in flight")
            if self._snapshot is None:
                lost = self.lost or int(self._failed)
                stop = self._shutdown
                HEAD.pack_into(
                    self.data,
                    0,
                    b"M2H2" if stop else b"M2H1",
                    ROW.size,
                    self.count,
                    lost,
                )
                self._snapshot = bytes(
                    memoryview(self.data)[: HEAD.size + self.count * ROW.size]
                ) + (stop.footer() if stop else b"")
            return self._snapshot

    def export(self, path):
        """Publish a verified local capture exclusively. No joint boot identity."""
        data = self.seal()
        rows = decode(data)
        path = Path(path)
        with tempfile.TemporaryDirectory(dir=path.parent) as directory:
            staged = Path(directory) / "capture"
            with staged.open("xb") as output:
                require(output.write(data) == len(data), "short host trace write")
                output.flush()
                os.fsync(output.fileno())
            require(staged.read_bytes() == data, "host trace readback mismatch")
            os.link(staged, path)  # Atomic publication, never replace prior evidence.
        return {
            "rows": len(rows),
            "bytes": len(data),
            "sha256": hashlib.sha256(data).hexdigest(),
        }


class _Shutdown:
    """Observe one stop. No recorder lock, join or validation before DISARM."""

    def __init__(self, c):
        self.controller, self.bridge, self.lock = c, c.bridge, c.lock
        self.event, self.epoch, self.generation = (
            c.stop_event,
            c.trace_epoch,
            c.generation,
        )
        self.command = self.returned = None
        self.valid = False

    def matches(self, c):
        return (
            self.valid
            and c is self.controller
            and c.lock is self.lock
            and c.bridge is self.bridge
            and c.stop_event is self.event
            and self.event.is_set()
            and c.trace_epoch == self.epoch
            and c.mode == "off"
            and c.generation == self.generation + 1
            and not c.arm_pending
            and c.seq == self.command
            and (not c.feedback or not c.feedback.enabled)
        )

    def notified(self, c, boundary, previous, pending, nested):
        self.valid = (
            self.command is None
            and previous == "shadow"
            and not pending
            and not nested
            and self.lock._is_owned()
        )
        self.boundary, self.command = boundary, c.seq
        self.valid = self.matches(c)

    def footer(self):
        if self.returned is None or not self.matches(self.controller):
            return b""  # Keep the raw slots, force an incomplete M2H2.
        return FOOT.pack(
            self.boundary,
            self.epoch,
            self.command,
            self.requested,
            self.signalled,
            self.acquired,
            self.begin,
            self.end,
            self.low,
            self.returned,
        )


class _Visit:
    def __init__(self, trace, controller, kind, requested):
        self.trace = trace
        self.controller = controller
        self.lock = controller.lock
        self.kind, self.requested = kind, requested
        self.index, self.frame = -1, None
        self.point = self.begin = self.end = self.command = self.gate = 0
        self.outcome = IGNORED if kind == RX else REJECTED

    def __enter__(self):
        trace = self.trace
        nested = self.lock._is_owned()
        self.attempt = trace.ns()
        self.lock.__enter__()
        try:
            self.acquired = trace.ns()
            if trace.count < trace.capacity:
                self.index = trace.count
                trace.count += 1
            else:
                trace.lost += 1
            self.invalid = nested or self.lock is not trace.lock
            return self
        except BaseException:
            self.lock.__exit__(None, None, None)
            raise

    def __exit__(self, typ, value, tb):
        c, trace = self.controller, self.trace
        try:
            epoch = c.trace_epoch
            unsafe = int(self.invalid or c.mode != "shadow" or c.arm_pending)
            if not self.invalid and trace._shutdown and trace._shutdown.matches(c):
                unsafe = AFTER_STOP
            rx = self.requested if self.kind == RX else round(c.rx_time * 1e9)
            if self.kind == RX and self.outcome == PUBLISHED:
                trace.publish_read_feedback(rx, self.end)
            low = trace.ns()
        finally:
            self.lock.__exit__(typ, value, tb)
        high = trace.ns()
        if self.index < 0:
            return
        f = self.frame
        ROW.pack_into(
            trace.data,
            HEAD.size + ROW.size * self.index,
            self.index + 1,
            self.kind,
            FAILED if typ else self.outcome,
            epoch,
            f.seq if f else 0,
            f.sample_us if f else 0,
            self.command,
            1 if f and f.enabled else unsafe,
            self.requested,
            self.attempt,
            self.acquired,
            self.point,
            self.begin,
            self.end,
            low,
            high,
            rx,
            self.gate,
        )
        # Notify only after a successful periodic DISARM and trace write.
        # The lock has already been released. No wake on mere publication,
        # deferral, rejection, stop, or a failed/overflowed visit.
        if (
            self.outcome == SENT
            and self.kind == TX
            and f is not None
            and f.seq >= FINISH_SEQ
            and not f.enabled
            and not unsafe
            and typ is None
            and isinstance(getattr(c, "stop_event", None), ReadoutSignal)
        ):
            c.stop_event.sent_finish()


def decode(data):
    """Reject inconsistent ordering, epochs, publication or source identities."""
    require(len(data) >= HEAD.size, "truncated M2H1")
    magic, width, count, lost = HEAD.unpack_from(data)
    require(magic in (b"M2H1", b"M2H2") and width == ROW.size, "M2H1 format")
    end = HEAD.size + count * width
    stop = None
    if magic == b"M2H2":
        require(len(data) == end + FOOT.size, "incomplete M2H2")
        stop = Stop(*FOOT.unpack_from(data, end))
        require(
            0 < stop.boundary <= count
            and 0
            < stop.requested
            <= stop.signalled
            <= stop.acquired
            <= stop.begin
            <= stop.end
            <= stop.low
            <= stop.returned,
            "invalid stop interval",
        )
    require(
        count and not lost and (stop is not None or len(data) == end), "incomplete M2H1"
    )
    rows = [Event(*r) for r in ROW.iter_unpack(memoryview(data)[HEAD.size : end])]
    latest = previous = sent = None
    tail = set()
    for i, r in enumerate(rows, 1):
        after = stop is not None and i > stop.boundary
        require(
            r.ordinal == i
            and r.unsafe == (AFTER_STOP if after else 0)
            and r.epoch == rows[0].epoch,
            "invalid session or slot",
        )
        if after:
            # One serial RX producer can be waiting on the controller lock.
            # The sole worker exits after its first rejected dispatch.
            require(r.kind not in tail, "duplicate activity after stop")
            tail.add(r.kind)
            require(
                stop.low <= r.acquired
                and (
                    (r.kind == TX and r.outcome == REJECTED)
                    or (r.kind == RX and r.requested <= stop.signalled)
                ),
                "unexpected activity after stop",
            )
        elif stop:
            require(r.release_lo <= stop.acquired, "stop overlaps prior event")
            if r.outcome == SENT:
                require(r.point <= stop.signalled, "send after stop signal")
        require(
            r.requested <= r.attempt <= r.acquired <= r.release_lo <= r.release_hi,
            "lock interval",
        )
        require(
            not previous or previous.release_lo <= r.acquired,
            "overlapping critical sections",
        )
        previous = r
        if r.kind == RX:
            require(
                not r.command and not r.gate and r.requested == r.rx_ns, "invalid RX"
            )
            if r.outcome == IGNORED:
                require(not (r.point or r.begin or r.end), "ignored publication")
                continue
            require(r.outcome == PUBLISHED, "failed RX")
            if latest:
                require(
                    0 < (r.source - latest.source) & MASK < 2**31, "source regression"
                )
            latest = r
        else:
            require(
                r.kind == TX and r.outcome in (SENT, REJECTED, DEFERRED), "failed TX"
            )
            require(r.acquired <= r.point <= r.release_lo, "decision outside lock")
            require(not sent or r.gate == sent.point + 14_000_000, "gate changed")
            if latest:
                require(
                    (r.source, r.sample_us, r.rx_ns)
                    == (latest.source, latest.sample_us, latest.rx_ns),
                    "unpublished source",
                )
            if r.outcome != SENT:
                require(not (r.begin or r.end or r.command), "invalid unsent")
                if r.outcome == DEFERRED:
                    require(r.point < r.gate, "unnecessary defer")
                continue
            require(
                latest is not None
                and r.point >= r.gate
                and 0 <= r.point - r.rx_ns < 75_000_000,
                "gate or stale source",
            )
            if sent:
                require(
                    r.source // 2 > sent.source // 2
                    and r.command == (sent.command + 1) & MASK,
                    "slot reuse or command gap",
                )
            sent = r
        require(
            r.acquired <= r.point <= r.begin <= r.end <= r.release_lo, "event order"
        )
    if stop:
        require(
            stop.epoch == rows[0].epoch
            and sent is not None
            and stop.command == (sent.command + 1) & MASK,
            "wrong stop origin",
        )
    return rows


@lru_cache(maxsize=16)
def method(source, cls, name):
    """Take just one method body, excluding module initialization and decorators."""
    (owner,) = [
        n
        for n in ast.parse(source).body
        if isinstance(n, ast.ClassDef) and n.name == cls
    ]
    (fn,) = [n for n in owner.body if isinstance(n, ast.FunctionDef) and n.name == name]
    return ast.get_source_segment(source, fn)


def change(text, old, new):
    require(text.count(old) == 1, "ambiguous trace insertion")
    return text.replace(old, new)


def instrument(rx, tx):
    rx = change(
        rx,
        "with self.lock:\n            old = self.feedback",
        "with trace.visit(self, RX, round(now*1e9)) as mark:\n"
        "            mark.frame = fb\n            old = self.feedback",
    )
    rx = change(
        rx,
        "            self.feedback, self.rx_time = fb, now",
        """
            mark.point = self.trace_events[-1]['ns']
            mark.begin = trace.ns()
            self.feedback, self.rx_time = fb, now
            mark.end = trace.ns()
            mark.outcome = PUBLISHED""",
    )
    tx = change(tx, "with c.lock:", "with trace.visit(c, TX, requested) as mark:")
    tx = change(
        tx,
        "            fb=self.ready(now)",
        """            mark.point = now
            mark.frame = c.feedback
            mark.gate = self.next_ns
            fb=self.ready(now)""",
    )
    tx = change(
        tx,
        "if now<self.next_ns:return self.next_ns-now",
        "if now<self.next_ns:\n                mark.outcome = DEFERRED\n"
        "                return self.next_ns-now",
    )
    tx = change(
        tx,
        "            c._send_motion_locked(fb,0,fb.targets)\n            end=time.monotonic_ns()",
        """            mark.begin = trace.ns()
            c._send_motion_locked(fb,0,fb.targets)
            end=time.monotonic_ns()
            mark.end = end
            mark.outcome = SENT
            mark.command = c.seq""",
    )
    return rx, tx


def load_methods(host, version, env, trace=None):
    """Build only the DISARM study's RX, send and scheduling methods in memory."""
    sources = []
    for name, digest in zip(
        ("controller.py", "posture_cockpit.py"), PINS[version], strict=True
    ):
        path = Path(host) / name
        raw = path.read_bytes()
        require(
            not path.is_symlink() and hashlib.sha256(raw).hexdigest() == digest,
            "unexpected host",
        )
        sources.append(raw.decode())
    ctrl, clock = sources
    rx = method(ctrl, "Controller", "receive")
    tx = method(clock, "IdleClock", "dispatch")
    if trace is not None:
        rx, tx = instrument(rx, tx)
    scope = dict(
        env,
        trace=trace,
        RX=RX,
        TX=TX,
        PUBLISHED=PUBLISHED,
        DEFERRED=DEFERRED,
        SENT=SENT,
    )
    functions = [rx, method(ctrl, "Controller", "_send_motion_locked"), tx]
    functions.extend(
        method(clock, "IdleClock", n) for n in ("__init__", "ready", "worker")
    )
    for fn in functions:
        exec(compile(fn, f"<{version}-offline>", "exec"), scope)  # noqa: S102 - pinned methods only
    return (
        type("Receiver", (), {n: scope[n] for n in ("receive", "_send_motion_locked")}),
        type(
            "IdleClock",
            (),
            {n: scope[n] for n in ("__init__", "ready", "dispatch", "worker")},
        ),
    )
