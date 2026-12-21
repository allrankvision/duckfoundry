"""Exercise one-shot cancellation at the pinned controller's host callback.

No real Bridge, firmware, web server or motor. Run against the patched host
in the controller worktree. The already-entered notify is a counterexample
to inferring a physical stop from a host response.
"""

import argparse
import gc
import hashlib
import sys
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace as NS
from unittest.mock import patch

PIN = "bd9df65277e23380dc805996e244b74ee3a36e4ae757c78478bf6e12c7ebab06"


class ObservedLock:
    """Stop waiting for the controller lock proves authentication has completed."""

    def __init__(self):
        self.base = threading.RLock()
        self.stopping = threading.Event()
        self.stopper = None

    def __enter__(self):
        if self.stopper == threading.get_ident():
            self.stopping.set()
        self.base.acquire()

    def __exit__(self, *args):
        self.base.release()


def load(host):
    source = host.read_bytes()
    if hashlib.sha256(source).hexdigest() != PIN:
        raise ValueError("unexpected controller source")
    with patch.dict(
        sys.modules,
        {
            "wire": NS(COMMAND=NS(pack=lambda *args: args[4])),
            "fastapi": NS(HTTPException=RuntimeError, Request=object),
        },
    ):
        # Compile the checked content, never reload by name from the worktree.
        scope = {"__name__": "offline_local"}
        exec(compile(source, str(host), "exec"), scope)  # noqa: S102 - pinned mock
    return scope["register_local"]


def trial(register, point):
    arrived, resume = threading.Event(), threading.Event()
    events = []

    def park():
        arrived.set()
        assert resume.wait(3)

    def health(_):
        if point == "health":
            park()

    def notify(name, mode):
        assert name == "duck_command" and mode == 7
        if point == "notify":
            park()
        events.append("notify")

    def idle(*_):
        pass

    fb = NS(
        enabled=False,
        flags=0,
        posture_status=0x100,
        servo_errors=[0] * 15,
        seq=1,
        sample_us=1,
    )
    c = NS(
        step=idle,
        lock=ObservedLock(),
        mode="shadow",
        _observe_passive_seat=idle,
        _check_imu_idle_locked=idle,
        _require_motion_available=idle,
        _require_feedback=lambda _: fb,
        arm_pending=False,
        _first_servo_alarm=None,
        trace_epoch=1,
        generation=0,
        feedback=fb,
        _disarm_now=lambda: events.append("disarm"),
        _battery_step_locked=health,
        seq=0,
        sent=0,
        bridge=NS(notify=notify),
        rx_time=1.0,
    )
    ui = NS(expose_api=lambda _m, _p, cb: setattr(ui, "call", cb))

    def gate(req):
        if req.start and point in ("auth", "epoch", "generation"):
            park()

    register(ui, c, idle, gate, "offline", 12345, False)

    def call(action, token="offline"):
        req = NS(headers={"x-m2-local": token}, start=action == "begin")
        try:
            return ui.call(req, {"op": action})
        except RuntimeError as exc:
            return exc.args[0]

    def stop():
        c.lock.stopper = threading.get_ident()
        return call("stop")

    with ThreadPoolExecutor(2) as pool:
        try:
            if point in ("auth", "epoch", "generation"):
                pending = pool.submit(call, "begin")
                assert arrived.wait(2)
                if point == "auth":
                    assert not call("stop")["active"]
                elif point == "epoch":
                    c.trace_epoch += 1
                else:
                    c.generation += 1
                resume.set()
                assert pending.result(2) == 409 and c.mode == "shadow" and not events
                return
            if point == "future":
                c.rx_time += 0.01
                assert call("begin") == 409 and c.mode == "shadow" and not events
                return
            assert call("stop", "invalid") == 403 and call("begin")["active"]
            work = pool.submit(c.step)
            assert arrived.wait(2)
            stopping = pool.submit(stop)
            assert c.lock.stopping.wait(2) and not stopping.done()
            resume.set()
            work.result(2)
            assert stopping.result(2)["stop"] == "operator"
            assert not call("stop")["active"] and call("begin") == 409
            assert events == (["notify", "disarm"] if point == "notify" else ["disarm"])
        finally:
            resume.set()


def check(host):
    if not __debug__:
        raise RuntimeError("requires assertions")
    register = load(host)
    thresholds = gc.get_threshold()
    clock = NS(monotonic=lambda: 1.0, monotonic_ns=lambda: 10**9)
    try:
        with patch.dict(register.__globals__, time=clock):
            for point in ("auth", "epoch", "generation", "future", "health", "notify"):
                for _ in range(20):
                    trial(register, point)
                    assert thresholds == gc.get_threshold()
                print(
                    point,
                    20,
                    "notify already entered" if point == "notify" else "no mode 7",
                )
    finally:
        gc.set_threshold(*thresholds)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("host", type=Path)
    check(parser.parse_args().host)
