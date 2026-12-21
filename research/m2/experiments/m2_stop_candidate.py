"""Derive a new local shadow candidate without editing any archived source."""

import argparse
import hashlib
from pathlib import Path

if __package__:
    from . import m2_shadow_load as shadow
    from .m2_host_timing import PINS
else:
    import m2_shadow_load as shadow
    from m2_host_timing import PINS

CONTROLLER = PINS["rt02"][0]
POSTURE = "fa198e192283c56cc1faad82442f8bdb2e252b0a159cce843358729fee62aeba"


def replace(s, a, b):
    if s.count(a) != 1:
        raise ValueError(f"expected one patch site: {a}")
    return s.replace(a, b)


def guard(s, signature, stop="raise ValueError('controller stopped')"):
    # Check inside the original ownership lock. A check in run alone
    # still allows a worker that was suspended at the step entry.
    head, rest = s.split(signature, 1)
    left, body = rest.split("with self.lock:\n", 1)
    indent = body[: len(body) - len(body.lstrip(" "))]
    return (
        head
        + signature
        + left
        + "with self.lock:\n"
        + indent
        + "if self.stop_event.is_set():\n"
        + indent
        + "    "
        + stop
        + "\n"
        + body
    )


def controller(raw):
    s = shadow.checked(raw, CONTROLLER).decode()
    s = replace(
        s,
        "class Controller:\n",
        "from m2_stop_fence import AdmissionClosed, StopFence\n\nclass Controller:\n"
        "    _m2_stopping = AdmissionClosed\n",
    )
    s = replace(
        s,
        "        self.stop_event = threading.Event()",
        """        self.stop_event = threading.Event()
        self._m2_fence = StopFence(self.stop_event)""",
    )
    # All ordinary notifications, including the unlocked calibration and
    # servo paths, must pass a single admission point. Body is digest pinned.
    head, tail = s.split("    def stop(self):\n")
    head = head.replace("self.bridge.notify(", "self._m2_notify(")
    # Reserve before assigning a command sequence. Neither a cancellation
    # nor a second check mid-send should create a phantom sequence gap.
    for name, action, args in (
        ("_send_motion_locked", "_m2_motion", ", fb, command_mode, target"),
        ("_disarm_now", "_m2_disarm", ""),
    ):
        signature = f"    def {name}(self{args}):"
        head = replace(
            head,
            signature,
            signature + f"\n        return self._m2_fence.send(self.{action}{args})\n\n"
            f"    def {action}(self{args}):",
        )
    if head.count("self._m2_notify('duck_command',") != 2:
        raise ValueError("unexpected command path")
    head = head.replace(
        "self._m2_notify('duck_command',", "self.bridge.notify('duck_command',"
    )
    head = replace(
        head,
        """        self.seq = (self.seq+1)&0xffffffff
        self.bridge.notify('duck_command', encode_command(self.seq, fb.sample_us, command_mode, target))""",
        """        number = (self.seq+1)&0xffffffff
        packet = encode_command(number, fb.sample_us, command_mode, target)
        self._m2_fence.notify_periodic(self, number, packet)""",
    )
    head = replace(
        head,
        "                self.step()\n            except Exception as exc:",
        """                self.step()
            except AdmissionClosed:
                break
            except Exception as exc:""",
    )
    head = head.replace(
        "if self.mode != 'calibrate' or self.generation != generation:",
        "if self.stop_event.is_set() or self.mode != 'calibrate' or self.generation != generation:",
    )
    head = guard(head, "    def set_mode(self, mode):")
    head = guard(head, "    def step(self):", "return")
    head = guard(head, "    def start_imu_calibration(self):")
    head = guard(head, "    def cal_center(self, index):")
    head = guard(head, "    def cal_sitting(self, positions):")
    head = guard(
        head, "    def _exchange_servo(self, op, target_id, payload, session=None):"
    )
    head = guard(
        head, "    def _wait_servo_reply(self, op, timeout=0.5, target_id=None):"
    )
    head = replace(
        head,
        """        with self.lock:
            self._check_roller_glide_locked(time.monotonic())
            # A stop arriving""",
        """        with self.lock:
            if self.stop_event.is_set():
                return
            self._check_roller_glide_locked(time.monotonic())
            # A stop arriving""",
    )
    head = replace(
        head,
        "            deadline += CONTROL_PERIOD\n",
        """            if self.stop_event.is_set():
                break
            deadline += CONTROL_PERIOD
""",
    )
    # Clear the pending replies under the controller lock. Neither the
    # fence nor the controller lock may be held while sending terminal
    # packets or waiting for an earlier notification to return.
    _, rest = tail.split("    def cycle_trace(self):", 1)
    return (
        head
        + """    def _m2_notify(self, name, payload):
        return self._m2_fence.send(self.bridge.notify, name, payload)

    def stop(self):
        self._m2_fence.stop(self._m2_terminal)

    def _m2_terminal(self):
        with self.lock:
            if self._imu_job['active']:
                self._imu_job_token += 1
                self._imu_job.update(state='cancelled', active=False, message='App stopped. Calibration cancelled.')
            previous = self.mode
            self.mode = 'off'; self.generation += 1; self.arm_pending = False
            self._cancel_actions_locked()
            if previous == 'calibrate':
                self.cal_done = [False]*15
                self.cal_expected_index = None
                self.cal_reply_event.set()
            elif previous == 'servo_debug':
                self.servo_expected_reply = None
                self.servo_reply_event.set()
            self.seq = (self.seq + 1) & 0xffffffff
            payload = encode_command(self.seq, 0, DISARM, self.policy.default_deg)
        try:
            if previous == 'calibrate':
                self.bridge.notify('duck_cal', encode_cal(CAL_EXIT))
            elif previous == 'servo_debug':
                self.bridge.notify('duck_servo', encode_servo(SERVO_EXIT, 10))
        finally:
            self._m2_fence.notify_terminal(self.bridge, payload)

    def cycle_trace(self):"""
        + rest
    ).encode()


def posture(raw):
    s = shadow.checked(raw, POSTURE).decode()
    s = replace(
        s,
        "self.seq = session.seq\n                    self.bridge.notify('duck_command', frame)",
        "self._m2_fence.send(self._m2_posture_send, session.seq, frame)",
    )
    s = replace(
        s,
        "    def _posture_tick(self, generation):",
        """    def _m2_posture_send(self, seq, frame):
        self.seq = seq
        self.bridge.notify('duck_command', frame)

    def _posture_tick(self, generation):""",
    )
    s = guard(s, "    def step(self):", "return")
    s = guard(s, "    def _posture_tick(self, generation):", "return")
    s = guard(s, "    def set_mode(self, mode):")
    s = guard(s, "    def request_posture(")
    s = guard(s, "        status = self._posture_status()\n")
    return s.encode()


def cockpit(raw):
    s = shadow.checked(raw, PINS["rt02"][1]).decode()
    return replace(
        s,
        "            c._send_motion_locked(fb,0,fb.targets)",
        """            try:
                c._send_motion_locked(fb,0,fb.targets)
            except c._m2_stopping:
                return 0""",
    ).encode()


def candidate(files):
    return {
        "controller.py": controller(files["controller.py"]),
        "posture_controller.py": posture(files["posture_controller.py"]),
        "posture_cockpit.py": cockpit(files["posture_cockpit.py"]),
        "m2_stop_fence.py": Path(__file__).with_name("m2_stop_fence.py").read_bytes(),
    }


def servo_log(raw):
    s = shadow.checked(
        raw, "4f4981376fcaedf58d6e5682f31876a6666b6b53a523707f716ed1132deacb0b"
    ).decode()
    s = replace(
        s,
        "from logging.handlers import RotatingFileHandler",
        "from m2_stop_lifecycle import ObservedFile as RotatingFileHandler",
    )
    s = replace(s, "event := self.events.get()", "event := self.drain.take()")
    s = replace(
        s, "import queue\n", "import queue\nfrom m2_stop_lifecycle import LogDrain\n"
    )
    s = replace(
        s,
        "        self.events = queue.Queue(maxsize=128)",
        """        self.events = queue.Queue(maxsize=128)
        self.drain = LogDrain(self.events)""",
    )
    s = replace(
        s,
        "        self.file.close()",
        "        self.file.close()\n        self.drain.drained.set()",
    )
    s = replace(
        s,
        "        self.events.put(None)\n        self.writer.join()",
        """        self.drain.close(self.writer)
        if self.file.emit_failures:
            raise OSError(f'servo log lost writes ({self.file.emit_failures} errors)')""",
    )
    s = replace(
        s,
        "            self.events.put_nowait(row)",
        "            if not self.drain.submit(row):\n                return",
    )
    return s.encode()


def recovery(raw):
    """A stalled auxiliary probe must not prevent cleanup of unrelated services."""
    s = shadow.checked(
        raw, "b4761fcb0cf9438727c035a8e95bfa1db684073f8566fb287c2f63871146008d"
    ).decode()
    s = replace(
        s,
        "        self.thread.join()",
        """        self.thread.join(timeout=.6)
        if self.thread.is_alive():
            raise TimeoutError('recovery shutdown timeout')""",
    )
    s = replace(
        s,
        "        bridge.connect(timeout=timeout)",
        """        if not self.stop.is_set() and not self.controller.stop_event.is_set():
            bridge.connect(timeout=timeout)""",
    )
    s = replace(
        s,
        "        bridge.disconnect()",
        """        if self.stop.is_set() or self.controller.stop_event.is_set():
            return
        bridge.disconnect()
        if self.stop.is_set() or self.controller.stop_event.is_set():
            return""",
    )
    return s.encode()


def mouth(raw):
    """Use a private path only once. Refuse an occupied name, even a socket."""
    s = shadow.checked(
        raw, "4d3f19518f569f194ff5b2f0f488d7494e2b343e0151c601e27768ebe11da523"
    ).decode()
    start = s.index("        if self.path.exists():")
    end = s.index("        self.socket.settimeout(.1)", start)
    s = (
        s[:start]
        + """        if self.socket is not None or self.stop.is_set():
            raise RuntimeError('spent mouth receiver')
        self.socket = socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM)
        self.socket.bind(str(self.path))
        self._node = self.path.lstat()
        if not stat.S_ISSOCK(self._node.st_mode):
            raise RuntimeError('mouth path changed during bind')
        self.path.chmod(0o600)
"""
        + s[end:]
    )
    s = replace(
        s,
        "                    self.dispatch(**body)",
        "                    if self.stop.is_set(): break\n                    self.dispatch(**body)",
    )
    return (
        s[: s.index("    def close(self):", s.index("class MouthReceiver:"))]
        + """    def close(self):
        self.stop.set()
        if self.socket is None:
            return
        try:
            if self.thread is not None and self.thread.ident is not None:
                self.thread.join(timeout=.3)
                if self.thread.is_alive():
                    raise TimeoutError('mouth receiver still alive')
        finally:
            self.socket.close()
            node = getattr(self, '_node', None)
            if node is not None:
                self._node = None
                try:
                    current = self.path.lstat()
                except FileNotFoundError:
                    current = None
                if current is not None:
                    if not stat.S_ISSOCK(current.st_mode) or not os.path.samestat(node, current):
                        raise RuntimeError('mouth path replaced')
                    self.path.unlink()
"""
    ).encode()


def owner_main(main):
    raw = shadow.checked(
        main,
        "398de1228d2c02123399d3d9790f1cdb410569b9687d16b26995a82761d20545",
    ).decode()
    prefix, _ = raw.split("\nbridge_recovery.start()\n")
    prefix = replace(
        prefix,
        "\nregister_posture(ui, access, require_cockpit)",
        "\nidle_clock = register_posture(ui, access, require_cockpit)",
    )
    return (
        prefix
        + """
from m2_stop_lifecycle import run as run_services
run_services(controller, idle_clock, worker, bridge, bridge_recovery,
             avoidance, tof, ipc, mouth_receiver, access, voice, App)
"""
    ).encode()


def defer_clock(cockpit):
    code = replace(cockpit.decode(), "    clock.start()\n", "")
    return (code.rstrip() + "\n    clock.tape = tape\n    return clock\n").encode()


def lifecycle(files):
    """Defer the clock until the owner can stop and join both threads."""
    result = candidate(files)
    result["servo_feedback_log.py"] = servo_log(files["servo_feedback_log.py"])
    result["main.py"] = owner_main(files["main.py"])
    result["posture_cockpit.py"] = defer_clock(result["posture_cockpit.py"])
    result["m2_stop_lifecycle.py"] = (
        Path(__file__).with_name("m2_stop_lifecycle.py").read_bytes()
    )
    return result


def stage(archive, output, *, services=False):
    source = shadow.sources(archive)
    files = lifecycle(source) if services else candidate(source)
    for name, raw in files.items():
        compile(raw, name, "exec")
    output.mkdir()
    for name, raw in files.items():
        (output / name).write_bytes(raw)
        print(hashlib.sha256(raw).hexdigest(), name)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--lifecycle", action="store_true")
    args = parser.parse_args()
    stage(args.archive, args.output, services=args.lifecycle)
