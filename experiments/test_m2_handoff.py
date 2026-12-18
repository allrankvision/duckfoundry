"""Offline dispatch test with the stock step deliberately parked after the mode check."""

import sys
import threading
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from runpy import run_path
from types import SimpleNamespace
from unittest.mock import patch

# Only exercise dispatch. Neither a packet nor a network service is available.
with patch.dict(
    sys.modules,
    {
        "wire": SimpleNamespace(COMMAND=None),
        "fastapi": SimpleNamespace(HTTPException=RuntimeError, Request=object),
    },
):
    register_local = run_path(str(Path(__file__).parent / "firmware/m2_local_host.py"))[
        "register_local"
    ]


def check_dispatch():
    entered, release, authorized = (
        threading.Event(),
        threading.Event(),
        threading.Event(),
    )

    def old():
        entered.set()
        assert release.wait(1)
        assert c.mode == "shadow"

    def feedback(mask):
        assert mask == 32767
        c.rx_time = time.monotonic()
        return SimpleNamespace(
            enabled=False, flags=0, posture_status=256, servo_errors=[0] * 15, seq=1
        )

    def nothing(*args):
        pass

    c = SimpleNamespace(
        step=old,
        _observe_passive_seat=nothing,
        lock=threading.RLock(),
        mode="shadow",
        _require_motion_available=nothing,
        _check_imu_idle_locked=nothing,
        _require_feedback=feedback,
        arm_pending=False,
        _first_servo_alarm=None,
        trace_epoch=0,
        generation=0,
        feedback=None,
        _disarm_now=nothing,
    )
    c.feedback = feedback(32767)
    ui = SimpleNamespace()
    ui.expose_api = lambda method, path, callback: setattr(ui, "callback", callback)
    register_local(
        ui, c, nothing, lambda req: authorized.set(), "offline", 12345, False
    )
    req = SimpleNamespace(headers={"x-m2-local": "offline"})
    with ThreadPoolExecutor(2) as pool:
        previous = pool.submit(c.step)
        assert entered.wait(1)
        begin = pool.submit(ui.callback, req, {"op": "begin"})
        assert authorized.wait(1)
        time.sleep(0.01)
        assert not begin.done() and c.mode == "shadow"
        release.set()
        previous.result(timeout=1)
        assert begin.result(timeout=1)["active"]
        assert (
            ui.callback(req, {"op": "stop"})["stop"] == "operator"
            and c.mode == "shadow"
        )


class Handoff(unittest.TestCase):
    def test_concurrent_begin(self):
        for _ in range(20):
            check_dispatch()
