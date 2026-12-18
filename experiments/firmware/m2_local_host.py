"""Temporary one-shot intent source, registered by the installed cockpit."""

import collections
import gc
import hmac
import threading
import time
from contextlib import nullcontext

from fastapi import HTTPException, Request
from wire import COMMAND


def register_local(ui, controller, owner, require_cockpit, token, tag, hold):
    state = {"used": False, "stop": None}
    # A begin must not change mode between the dispatch check and the
    # stock step reading it. Do not extend controller.lock over inference.
    transition = threading.Lock()
    old_step = controller.step
    old_receive = controller._observe_passive_seat
    rows = collections.deque(maxlen=25000)
    mode = "m2_local"

    def receive(row):
        if controller.mode == mode or state["used"] and len(rows) < 24500:
            rows.append(row)
        old_receive(row)

    def stop(reason):
        state["stop"] = reason
        controller.mode = "shadow"
        controller.generation += 1
        gc.set_threshold(*state["gc"])
        controller._disarm_now()

    def step():
        with transition:
            return dispatch()

    def dispatch():
        with controller.lock:
            if controller.mode == mode:
                try:
                    now = time.monotonic()
                    controller._battery_step_locked(now)
                    controller._require_motion_available()
                    fb = controller._require_feedback(32767)
                    if (
                        not 0 <= now - controller.rx_time < 0.075
                        or fb.servo_errors is None
                        or any(fb.servo_errors)
                        or fb.flags & 28
                        or now > state["limit"]
                        or controller.trace_epoch != state["epoch"]
                    ):
                        return stop("health")
                    phase = fb.posture_status
                    if phase in (0x105, 0x108):
                        return stop("finished" if phase == 0x105 else "mcu_fault")
                    if phase not in (0x100, 0x101, 0x102, 0x103, 0x104, 0x107, 0x109):
                        return stop("unknown_phase")
                    controller.seq = (controller.seq + 1) & 0xFFFFFFFF
                    fields = [float(tag), 2.0 if phase == 0x102 else 1.0] + [0.0] * 13
                    controller.bridge.notify(
                        "duck_command",
                        COMMAND.pack(
                            b"DQC1",
                            controller.seq,
                            fb.sample_us,
                            75000,
                            7,
                            0,
                            0,
                            *fields,
                        ),
                    )
                    controller.sent += 1
                    return
                except Exception as exc:  # noqa: BLE001 - all transport errors must disarm
                    stop(str(exc))
                    return
        return old_step()

    controller.step = step
    controller._observe_passive_seat = receive

    def local(request: Request, body: dict):
        require_cockpit(request)
        if not hmac.compare_digest(request.headers.get("x-m2-local", ""), token):
            raise HTTPException(403, "Local trial only")
        action = body.get("op")
        with transition if action == "begin" else nullcontext(), controller.lock:
            if action == "begin":
                owner()
                controller._require_motion_available()
                controller._check_imu_idle_locked()
                fb = controller._require_feedback(32767)
                if (
                    state["used"]
                    or controller.mode != "shadow"
                    or controller.arm_pending
                    or fb.enabled
                    or fb.flags & 28
                    or fb.posture_status != 0x100
                    or fb.servo_errors is None
                    or any(fb.servo_errors)
                    or time.monotonic() - controller.rx_time >= 0.05
                    or controller._first_servo_alarm is not None
                ):
                    raise HTTPException(409, "No idle start")
                state.update(
                    used=True,
                    epoch=controller.trace_epoch,
                    limit=time.monotonic() + (11 if hold else 227),
                    gc=gc.get_threshold(),
                )
                gc.set_threshold(0, *state["gc"][1:])
                controller.generation += 1
                controller.mode = mode
            if action == "stop" and controller.mode == mode:
                stop("operator")
            active = controller.mode == mode
            result = {
                "active": active,
                "stop": state["stop"],
                "seq": controller.feedback.seq,
                "phase": controller.feedback.posture_status,
                "on": controller.feedback.enabled,
                "frames": len(rows),
            }
            if action == "export" and not active and not controller.feedback.enabled:
                result["rows"] = list(rows)
        if action == "report" and not active:
            result["words"] = [
                controller.bridge.call("duck_m2_read", i, timeout=0.15)
                for i in range(32)
            ]
            diag = [
                controller.bridge.call("duck_m2_read", i, timeout=0.15)
                for i in range(32, 40)
            ]
            result["power"] = {
                "min_on_decivolts": diag[0],
                "min_on_id": diag[1],
                "min_on_seq": diag[2],
                "health_bits": diag[3],
                "fault_seq": diag[4],
                "fault_min_id": diag[5],
                "fault_min_decivolts": diag[6],
                "fault_max_decivolts": diag[7] & 255,
                "fault_max_celsius": diag[7] >> 8,
            }
        return result

    ui.expose_api("POST", "/api/posture/v1/local-trial", local)
