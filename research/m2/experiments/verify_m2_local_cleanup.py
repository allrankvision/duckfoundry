"""Check the offline cleanup candidate against in-memory registration races.

Pass a copy of the pinned baseline with m2_local_cleanup.patch applied.
No actual Bridge, routing framework or controller is started.
"""

import argparse
import gc
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace as NS
from unittest.mock import patch

import verify_m2_stop_pending as pending

PIN = "e6211f8c069b6ab3cb1fff3ee7708501ad5184ab1be5fd9ffaf9777de55ea238"


def trial(register, scenario):
    def idle(*_):
        pass

    fb = NS(enabled=False, flags=0, posture_status=256, servo_errors=[0] * 15, seq=1)
    c = NS(
        feedback=fb, step=idle, _observe_passive_seat=idle, lock=threading.Lock(),
        mode="shadow", trace_epoch=1, generation=0, rx_time=1.0, arm_pending=False,
        _require_motion_available=idle, _require_feedback=lambda _: fb,
        _check_imu_idle_locked=idle, _first_servo_alarm=None, _disarm_now=idle,
    )
    old, new = NS(), NS()
    old.expose_api = lambda method, path, cb: setattr(old, "call", cb)
    register(old, c, idle, idle, "old", 100, False)
    entered, resume = threading.Event(), threading.Event()

    def call(ui, key, op):
        try:
            return ui.call(NS(headers={"x-m2-local": key}), {"op": op})
        except RuntimeError as exc:
            return exc.args[0]

    def auth(_):
        entered.set()
        assert resume.wait(3)

    def expose(method, path, cb):
        new.call = cb
        if scenario == "delayed":
            new.start = pool.submit(call, new, "new", "begin")
            assert entered.wait(2)
        else:
            assert call(new, "new", "begin") == 409
        # Old stop must complete while registration and possibly auth are parked.
        stopped = pool.submit(call, old, "old", "stop").result(2)
        assert not stopped["active"] and stopped["stop"] == "operator"
        assert c.mode == "shadow" and c.generation == 0

    new.expose_api = expose
    with ThreadPoolExecutor(max_workers=2) as pool:
        try:
            gate = auth if scenario == "delayed" else idle
            register(new, c, idle, gate, "new", 100, False)
        finally:
            resume.set()
        if scenario == "delayed":
            assert new.start.result(2) == 409
    assert c.mode == "shadow" and c.generation == 0
    assert call(old, "old", "begin") == 409
    assert call(new, "old", "begin") == 403
    assert call(new, "new", "begin")["active"]
    assert call(new, "new", "stop")["stop"] == "operator"


def check(host):
    if not __debug__:
        raise RuntimeError("requires assertions")
    with patch.object(pending, "PIN", PIN):
        pending.check(host)
        register = pending.load(host)
    thresholds = gc.get_threshold()
    try:
        with patch.dict(register.__globals__, time=NS(monotonic=lambda: 1.0)):
            for scenario in ("immediate", "delayed"):
                for _ in range(30):
                    trial(register, scenario)
                    assert gc.get_threshold() == thresholds
                print(scenario, 30, "early rejected, stop and fresh begin passed")
    finally:
        gc.set_threshold(*thresholds)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("host", type=Path)
    check(parser.parse_args().host)
