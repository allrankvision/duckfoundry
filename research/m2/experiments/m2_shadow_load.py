"""Opt-in CPU-only rt02 shadow workload for verify_m2_stream's private peer.

Stage only pinned control libraries, never the app launcher or its routes.
No model action can be the payload of a notification.
"""

import ast
import gc
import hashlib
import json
import struct
import sys
import tarfile
import tempfile
import threading
import time
from pathlib import Path
from types import SimpleNamespace

if __package__:
    from . import m2_cpu_load, m2_shadow_events, m2_stream_buffer
    from . import m2_host_timing as host
else:
    import m2_cpu_load
    import m2_host_timing as host
    import m2_shadow_events
    import m2_stream_buffer

HERE = Path(__file__).resolve().parent
BASE = HERE.parent / "runs/m2-independent-emn1auk4/release/python"
PIN = "d0234c2b21d46dab53aeb1f304b23c5d0e6bee034159edc891a0a8eebce26ef0"
TAPES = ("tape0.bin", "tape1.bin", "tape2.bin")
FILES = ("shadow.json", *TAPES)
MODEL = "xgoduck_walk.onnx"
COMMAND = struct.Struct("<4sIIIBBH15f")
SENSORS = struct.Struct("<6h15f")
SAMPLE_HASH = "301f9bb7cba058f3987348b477c3ec63c104e827fc8ebad55fad552f36ec6caa"
require = host.require


def checked(raw, digest):
    require(hashlib.sha256(raw).hexdigest() == digest, "unexpected shadow library")
    return raw


def sample_block():
    """Only measured IMU and angles, no commands, flags, or original clocks."""
    path = HERE.parent / "runs/m2-controller-20261218-onsite/diag01/trace.json"
    data = checked(
        path.read_bytes(),
        "5149788d2d2493535d719175d329891c346a28d31bc1066c36d00ec8cbd8bc17",
    )
    rows = [r for r in json.loads(data)["rows"] if 4997 <= r["seq"] <= 5060]
    require(
        [r["seq"] for r in rows] == list(range(4997, 5061))
        and all(r["imu_ok"] and r["mask"] == 32767 for r in rows),
        "bad sensor window",
    )
    return checked(
        b"".join(
            SENSORS.pack(
                *(round(v * 16384 / 9.8) for v in r["imu_acc_ms2"]),
                *(round(v * 32) for v in r["imu_gyro_dps"]),
                *r["angles"],
            )
            for r in rows
        ),
        SAMPLE_HASH,
    )


def sources(archive):
    pins = json.loads(checked((HERE / "m2_stream_tools/shadow.json").read_bytes(), PIN))
    with tarfile.open(archive / "release.tar.gz", "r:gz") as bundle:
        files = {
            name: checked(bundle.extractfile("./python/" + name).read(), digest)
            for name, digest in pins["rt02"].items()
        }
    for name, digest in pins["base"].items():
        files[name] = checked((BASE / name).read_bytes(), digest)
    for name, digest in zip(
        ("controller.py", "posture_cockpit.py"), host.PINS["rt02"], strict=True
    ):
        files[name] = checked((archive / "host" / name).read_bytes(), digest)
    return files


def helpers(main):
    allowed = {
        "_boot_key",
        "_reply_origin_fresh",
        "_settings_parse",
        "receive_boot_settings",
        "receive_boot_error",
        "receive_reply_origin",
        "receive_boot_survey",
        "receive_pair",
    }
    nodes = [
        n
        for n in ast.parse(main).body
        if isinstance(n, ast.FunctionDef) and n.name in allowed
    ]
    require(len(nodes) == len(allowed), "missing shadow callbacks")
    return compile(ast.Module(nodes, type_ignores=[]), "<auxiliary receivers>", "exec")


class DisarmOnly:
    def __init__(self, bridge):
        self.bridge = bridge
        self.owner = None
        self.denied = False

    def notify(self, name, packet):
        c = self.owner
        try:
            require(name == "duck_command" and c.lock._is_owned(), "shadow outlet")
            # The independent clock uses the latest feedback targets. The
            # terminal notification uses source zero and the release default.
            if c.stop_event.is_set() and c.mode == "off":
                source, target = 0, c.policy.default_deg
            else:
                require(
                    c.mode == "shadow" and not c.arm_pending and not c.feedback.enabled,
                    "not idle",
                )
                source, target = c.feedback.sample_us, c.feedback.targets
                require(source != 0, "empty feedback time")
            require(
                packet == COMMAND.pack(b"DQC1", c.seq, source, 0, 0, 0, 0, *target),
                "unexpected command",
            )
        except Exception:
            self.denied = True
            raise
        return self.bridge.notify(name, packet)


def runtime(stack, archive, *, stop_fence=False, lifecycle=False, owner=False, compact=False):
    """One import namespace per CLI process, loaded before measuring."""
    import onnxruntime as ort

    ort.disable_telemetry_events()
    require(not compact or owner, "compact journal requires owner")
    files = sources(archive)
    if stop_fence or lifecycle:
        if __package__:
            from . import m2_stop_candidate
        else:
            import m2_stop_candidate
        derive = (
            m2_stop_candidate.lifecycle if lifecycle else m2_stop_candidate.candidate
        )
        files.update(derive(files))
    if owner:
        import m2_bundle_rehearsal as bundle

        raw = (archive / "transaction.json").read_bytes()
        require(
            bundle.sha(raw) == bundle.audit.TRANSACTION, "unexpected host transaction"
        )
        staged = bundle.host_files(
            {"python/" + k: v for k, v in files.items()}, json.loads(raw), compact=compact
        )
        bundle.service_files({"python/" + k: v for k, v in files.items()}, staged)
        for name, blob in staged.items():
            if name in files or name in (
                "m2_stop_lifecycle.py",
                "m2_stop_fence.py",
                "mouth_ipc.py",
                "bridge_recovery.py",
            ):
                files[name] = blob
            else:
                require((HERE / name).read_bytes() == blob, "reader changed")
    launcher = files.pop("main.py")
    main = helpers(launcher)
    cockpit = files.pop("posture_cockpit.py").decode()
    scope = {"threading": threading}
    exec(  # noqa: S102 - hash-pinned tape only
        compile(cockpit[: cockpit.index('"""Offline decoder')], "<tape>", "exec"), scope
    )
    exec(  # noqa: S102 - hash-pinned clock only
        compile(
            cockpit[cockpit.index("class IdleClock:") : cockpit.index("def rt_words(")],
            "<idle clock>",
            "exec",
        ),
        scope,
    )
    if owner:
        scope["Request"] = object
        exec(  # noqa: S102 - pinned registration with mock UI
            compile(
                cockpit[cockpit.index("def register_posture(") :],
                "<offline registration>",
                "exec",
            ),
            scope,
        )
    folder = Path(stack.enter_context(tempfile.TemporaryDirectory()))
    names = {Path(k).stem for k in files if k.endswith(".py")}
    require(
        not names.intersection(sys.modules), "use a fresh process for shadow workload"
    )
    for k, v in files.items():
        (folder / k).write_bytes(v)
    sys.path.insert(0, str(folder))
    stack.callback(sys.path.remove, str(folder))
    # Resolve named models from the verified directory even if the user
    # has a similarly named file in the current working directory.
    import controller
    import forward_avoidance
    import policy
    import posture_controller
    import servo_feedback_log

    if owner:
        from unittest.mock import patch

        import mouth_ipc

        with patch.dict(sys.modules, {"tof_status": SimpleNamespace(probe_stm32=None)}):
            import bridge_recovery
        sys.modules["bridge_recovery"] = bridge_recovery
    for name in names:
        require(
            Path(sys.modules[name].__file__) == folder / (name + ".py"),
            "shadow import mismatch",
        )
    load = policy.Policy.load

    def pinned(self, path=None, **kw):
        return load(self, folder / (path or MODEL), **kw)

    policy.Policy.load = pinned
    stack.callback(setattr, policy.Policy, "load", load)
    stack.callback(sys.setswitchinterval, sys.getswitchinterval())
    sys.setswitchinterval(0.001)
    return SimpleNamespace(
        folder=folder,
        controller=controller,
        posture=posture_controller,
        guard=forward_avoidance.ForwardAvoidance,
        servo=servo_feedback_log.ServoFeedbackLog,
        tape=scope["ShadowTape"],
        timer=scope["IdleClock"],
        callbacks=main,
        mouth=mouth_ipc if owner else None,
        recovery=bridge_recovery if owner else None,
        launcher=launcher if owner else None,
        register=scope.get("register_posture"),
        ort=ort.__version__,
    )


class Workload:
    def __init__(
        self,
        stack,
        lib,
        bridge,
        rx,
        dispatch,
        stop,
        case,
        trigger,
        hold,
        *,
        packed_cycles=0,
    ):
        self.lib = lib
        self.output = DisarmOnly(bridge)
        c = self.output.owner = self.c = lib.posture.PostureController(
            self.output, data_dir=lib.folder
        )
        c.attach_forward_avoidance(lib.guard(None))
        c.servo_feedback_log = lib.servo(lib.folder / "servo.log")
        stack.callback(c.servo_feedback_log.close)
        c.receive = rx.__get__(c)
        self.clock = clock = lib.timer(c)
        clock.dispatch = dispatch.__get__(clock)
        self.tape = tape = lib.tape()
        tape.attach(c)
        stack.callback(self.detach)
        self.packed_cycles = packed_cycles
        if packed_cycles:
            names = [getattr(m, "_policy", m).file for m in c._models()]
            self.warm = m2_stream_buffer.Rows(packed_cycles, "<IBQQQ", names)
            self.compute = m2_stream_buffer.Rows(packed_cycles, "<IBQQQ", names)
            self.observed = m2_stream_buffer.Rows(packed_cycles, "<IIIQQQ")
        else:
            self.warm = []
            self.compute = []
            self.observed = []
        self.delay = []
        self.cpu_pulse = None
        self.failures = []
        self.park = threading.Event()
        self.parked = threading.Event()
        self.release = threading.Event()
        self.handlers = {
            "controller": c,
            "_reply_origins": [None] * 3,
            "_settings_cache": (None,) * 15,
        }
        exec(lib.callbacks, self.handlers)  # noqa: S102 - named functions only
        self.aux = {
            m.removeprefix("receive_"): f
            for m, f in self.handlers.items()
            if m.startswith("receive_")
        }
        for key in ("diagnostics", "voltage", "boot_pd", "raw"):
            self.aux[key] = getattr(c, "receive_" + key)
        # Preserve PostureController.stop's finally clause above the traced
        # base method. Each CLI trial finishes before the next instance.
        old_stop = lib.controller.Controller.stop
        lib.controller.Controller.stop = lambda owner: stop(owner, *self.stop_log)
        stack.callback(setattr, lib.controller.Controller, "stop", old_stop)
        observed = clock.observe_step

        def sample(fb, started, elapsed):
            observed(fb, started, elapsed)
            self.observed.append(
                (
                    c.trace_cycle,
                    fb.seq,
                    c.feedback.seq,
                    round(started * 1e9),
                    round(elapsed * 1e9),
                    time.monotonic_ns(),
                )
            )

        clock.observe_step = sample

        def record(fn, name, warming):
            def wrapper(*args, **kw):
                begin = time.monotonic_ns()
                cpu = time.thread_time_ns()
                if not warming and self.park.is_set():
                    self.parked.set()
                    require(
                        self.release.wait(2), "stop did not return during inference"
                    )
                if (
                    not warming
                    and case == "inference"
                    and not self.delay
                    and c.feedback.seq >= trigger
                ):
                    seq = c.feedback.seq
                    time.sleep(hold / 1000)
                    self.delay.append((c.trace_cycle, seq, begin, time.monotonic_ns()))
                if not warming and case == "policy_cpu" and self.cpu_pulse is None:
                    source = c.feedback.seq
                    if source >= trigger:
                        self.cpu_pulse = m2_cpu_load.pulse(case, c, source, hold)
                try:
                    result = fn(*args, **kw)
                    require(result is not None, "no model output")
                except Exception as exc:
                    self.failures.append(type(exc).__name__)
                    raise
                (self.warm if warming else self.compute).append(
                    (
                        c.trace_cycle,
                        name,
                        begin,
                        time.monotonic_ns(),
                        time.thread_time_ns() - cpu,
                    )
                )
                return result

            return wrapper

        for m in c._models():
            # Walking policies delegate attribute writes. Wrap the underlying
            # policy once without recursively re-entering its input guard.
            policy = getattr(m, "_policy", m)
            policy.infer = record(policy.infer, policy.file, False)
            policy.warm = record(policy.warm, policy.file, True)
        self.thread = threading.Thread(target=c.run, name="shadow-50Hz", daemon=True)
        require(gc.isenabled(), "disabled GC")
        start = time.monotonic_ns()
        clock.boot_collect = [
            gc.collect(2),
            time.monotonic_ns() - start,
            gc.get_threshold(),
        ]

    def start(self, stack, trace, shutdown):
        self.stop_log = trace, shutdown
        self.thread.start()
        stack.callback(self.thread.join, 2)
        stack.callback(self.release.set)
        stack.callback(self.c.stop_event.set)

    def detach(self):
        if self.tape.collection_event in gc.callbacks:
            gc.callbacks.remove(self.tape.collection_event)

    def finish(self, out):
        c = self.c
        self.thread.join(2)
        require(
            not self.thread.is_alive()
            and not self.failures
            and not self.output.denied
            and not c.last_error
            and c.mode == "off"
            and c.generation == 1,
            "invalid shadow run: " + str(c.last_error),
        )
        self.detach()
        require(
            not self.tape.error
            and c.trace_cycle
            and c.inferred == len(self.compute) > 0
            and self.warm,
            "shadow coverage",
        )
        # Snapshot only after all producers and the GC observer have stopped.
        # ShadowTape.stop requires *live* feedback and cannot certify this file.
        for k, path in enumerate(TAPES):
            (out / path).write_bytes(self.tape.blocks[k][: self.tape.used[k]])
        if isinstance(c.trace_events, m2_shadow_events.Events):
            (out / "events.bin").write_bytes(c.trace_events.seal(c.trace_cycle))
            events = None
        else:
            events = [
                e
                for e in c.trace_events
                if e["kind"] in ("tick", "inference", "submit")
            ]
        require(
            events is None or sum(e["kind"] == "tick" for e in events) == c.trace_cycle,
            "truncated shadow events",
        )
        data = dict(  # noqa: C408
            format="M2-shadow-local-1",
            pins=PIN,
            ort=self.lib.ort,
            eligible_for_acceptance=False,
            clock={
                k: v
                for k, v in self.clock.stats().items()
                if k not in ("dispatch", "observe_step")
            },
            missed=c.loop_missed,
            observed=m2_stream_buffer.export(self.observed),
            delay=self.delay,
            warm=m2_stream_buffer.export(self.warm),
            compute=m2_stream_buffer.export(self.compute),
            events=events,
        )
        if self.packed_cycles:
            data["packed_cycles"] = self.packed_cycles
        if self.cpu_pulse is not None:
            data["cpu_pulse"] = self.cpu_pulse
        (out / "shadow.json").write_text(json.dumps(data, allow_nan=False))
