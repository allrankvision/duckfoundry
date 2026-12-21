"""Offline service tail with pinned policy, real threads, and a temporary UNIX peer."""

import gc
import json
import logging
import signal
import sys
import threading
import time
from contextlib import ExitStack
from pathlib import Path
from types import SimpleNamespace as NS

import m2_shadow_load as shadow
from m2_host_timing import require


class LocalLogger(logging.Logger):
    """Match Arduino's standalone loggers, separate even with identical names."""


def exercise(
    lib, failure, framework=None, *, link=False, router_restart=False, boot_probe=None, compact=None,
    readout_case=None,
):
    from unittest.mock import patch

    import m2_stop_lifecycle as life
    import wire
    from test_m2_readout import EARLY_FEEDBACK, ReadoutTests, append_refusal, msgpack

    fixture = ReadoutTests()
    fixture.setUp()
    fixture.stamped = True
    calls = []
    done = threading.Event()
    frames = []

    class Sink:
        address = "memory"

        def connect(self, timeout):
            require(timeout == 0, "unexpected reconnect")
            calls.append("connect")

        def provide(self, name, handler):
            require(name == "feedback" and callable(handler), "unexpected handler")

        def notify(self, name, packet):
            cmd = wire.COMMAND.unpack(packet)
            require(name == "duck_command" and cmd[4] == 0, "unexpected payload")
            frames.append(cmd[1:3])
            calls.append("pulse" if cmd[2] else "terminal")

        def disconnect(self):
            calls.append("disconnect")

    class Service:
        def __init__(self, name):
            self.name = name
            self.stop = threading.Event()
            self.thread = threading.Thread(target=self.stop.wait, daemon=True)
            self.server = NS(server_close=lambda: calls.append("release"))

        def start(self):
            self.thread.start()
            calls.append(self.name)
            if failure == self.name:
                raise OSError(failure)

        def close(self):
            self.stop.set()
            if self.thread.ident is not None:
                self.thread.join(1)
            calls.append("close " + self.name)
            if failure == "close " + self.name:
                raise OSError(failure)

    c = fixture.board.c = lib.posture.PostureController(Sink(), data_dir=lib.folder)
    if compact is not None:
        c._m2_compact = compact
    c.attach_forward_avoidance(lib.guard(None))
    log = c.servo_feedback_log = lib.servo(lib.folder / "feedback.log")
    routes = []
    ui = NS(expose_api=lambda method, path, fn: routes.append((method, path)))
    with patch.dict(sys.modules, {"fastapi.responses": NS(Response=object)}):
        clock = lib.register(ui, NS(controller=c), None)
    require(
        not hasattr(clock, "thread") and len(routes) == 7,
        "early start or missing routes",
    )
    tape = clock.tape
    c.seq = 20
    if failure == "clock":
        start = clock.start

        def broken_clock():
            start()
            raise OSError("clock")

        clock.start = broken_clock
    services = {
        n: Service(n)
        for n in (
            "bridge_recovery",
            "avoidance",
            "tof",
            "ipc",
            "mouth_receiver",
            "access",
            "voice",
        )
    }
    probing = threading.Event()
    probe_resume = threading.Event()

    def probe(address):
        require(address == "memory", "wrong probe")
        probing.set()
        require(probe_resume.wait(5), "unexpected probe timeout")

    recovery = services["bridge_recovery"] = lib.recovery.BridgeRecovery(
        c, {"feedback": c.receive}, probe=probe
    )
    if failure == "bridge_recovery":
        start_recovery = recovery.start

        def broken_recovery():
            start_recovery()
            raise OSError(failure)

        recovery.start = broken_recovery
    if failure == "stalled probe":
        c.started = time.monotonic() - 2
    mouth_path = Path(fixture.path).with_name("mouth.sock")
    mouth = services["mouth_receiver"] = lib.mouth.MouthReceiver(
        mouth_path, "offline", lambda **kw: None
    )
    if failure == "mouth_receiver":
        start_mouth = mouth.start

        def broken_mouth():
            start_mouth()
            raise OSError(failure)

        mouth.start = broken_mouth
    options = {}
    if link:
        import struct
        from unittest.mock import Mock

        import m2_router_archive as archive
        import m2_router_pair as pair
        from test_m2_router_pair import sample
        from test_m2_router_timing import sparse

        stats = Mock()
        stats.call.return_value = sample(1)
        if boot_probe is None:
            before = pair.read(stats)
        else:
            import m2_router_timing as timing

            stats.call.return_value["m2_ack_v2"] = sparse(1, [])
            before = timing.preflight(stats)
        (_, _, _, links), _ = pair.snapshot(before)
        fixture.stages = "link" if boot_probe is None else boot_probe.mode
        fixture.prepare_pages(links, fixture.stages)
        if fixture.stages == "slot":
            import m2_slot_fixture
            EARLY_FEEDBACK = m2_slot_fixture.FEEDBACK
        expected = bytes(range(16)) if boot_probe is None else boot_probe.startup
        options = {
            "segment_links": links,
            "with_stages": fixture.stages,
            "preflight": None if boot_probe is None else boot_probe.original,
            "expected_startup": expected,
            "router_before": before if boot_probe is not None else None,
        }
        if failure == "startup":
            fixture.startup = bytes(range(1, 17))
        lost = getattr(boot_probe, "lost", False)
        pages = fixture.board.full

        def full():
            pages()
            b = fixture.board.bound
            stamp = struct.unpack("<4I", fixture.startup)
            append_refusal(fixture.board, fixture.startup, lost)
            b.extend([0x4D324C31, b[9], b[5], 7, 8, 0, *stamp])
            if fixture.stages in ("rx", "budget", "first", "slot"):
                if lost:
                    boot_probe.append_rx_loss(fixture.board)
                else:
                    b.extend([0x4D325831, 0, 0, 5003, 5003, 8, *stamp] + [0] * 30)
                if fixture.stages in ("budget", "first", "slot"):
                    peak = [3000, 10070, 70, 90, 100, 110, 120, 144, 150, 151]
                    if fixture.stages == "slot":
                        peak[4] = 110  # same sample as the first C1 and I1 row
                    t = 20010000
                    tail = [5001, t+10070, t, t+3, t+4, t+5, t+10, t+30, t+40, t+95]
                    if fixture.stages in ("first", "slot"):
                        # Keep the longest tail on the preceding tick, independently of J2.
                        other = [5000] + [x - 10000 for x in tail[1:]]
                        other[-1] += 1
                        target = 5001 if lost else 0
                        b.extend([0x4D324A31, 3000, 2004, 0, 0, 0, *stamp] + peak + other + peak)
                        b.extend([0x4D324A32, target, target, target or 5003, 5003, 8, *stamp]
                                 + (tail if lost else [0] * 10))
                    else:
                        b.extend([0x4D324A31, 3000, 2004, 0, 0, 0, *stamp] + peak + tail + peak)

        slot_fault = getattr(boot_probe, "slot_fault", "")

        def terminal(ordinal, arg, reply):
            if readout_case is not None and len(fixture.board.packets) == 1:
                readout_case.first_page()
            if fixture.stages == "slot":
                packets = fixture.board.packets
                if packets[-1][0] >= m2_slot_fixture.COMPACT_OFFSET:
                    require(calls.count("terminal") == 1 and c.stop_event.is_set()
                            and (4186, 16) in packets, "early slot read")
                if (4186, 16) in packets[:-1]:
                    return m2_slot_fixture.disturb(packets, reply, slot_fault)
            if failure == "unstable J2" and fixture.board.packets[-2:] == [(5436, 20)] * 2:
                return reply[:108] + bytes([reply[108] ^ 1]) + reply[109:]
            if fixture.board.packets[-1] != (4186, 16):
                return reply
            require(
                calls.count("terminal") == 1 and c.stop_event.is_set(),
                "early terminal read",
            )
            if slot_fault == "empty":
                return bytes(192)
            words = [
                0x4D325A32,
                23 if slot_fault == "later" else 7,
                frames[-1][0],
                0,
                0,
                0xFFFFFFF0,
                183352 if readout_case is None else readout_case.last_seq + 2,
                5,
                1,
                20,
                16,
                0,
            ]
            return arg + struct.pack("<12I", *words) + fixture.startup + bytes(96)

        fixture.board.full = full
        fixture.board.fault = terminal
    else:
        fixture.prepare_pages(None, False)

    def fault(peer, packet):
        if boot_probe is not None and packet[1] == 1:
            packet[3] = boot_probe.bind(packet[3][4:20])
            if fixture.stages == "slot":
                m2_slot_fixture.append(fixture.board, boot_probe.slot_words)
        if packet[1] == 1 and failure == "version":
            packet[3] = 0
        return packet[1] == 2 and failure == "disconnect"

    def receive(seq, sample):
        c.receive(
            wire.STATE.pack(b"DQS2", 2, 225, 32767, seq, sample, sample, *([0] * 58))
            + wire.KNEE_LOAD.pack(0xF000, 0, 0)
        )

    def wait(fn):
        end = time.monotonic() + 3
        while not fn():
            require(time.monotonic() < end, "timeout")
            time.sleep(0.001)

    server = []

    def app():
        server.append(fixture.pool.submit(fixture.serve, fault))
        receive(10, 1)
        wait(lambda: hasattr(c, "_m2_trace") or done.is_set())
        if not done.is_set():
            require(not frames, "early dispatch")
            for seq, sample in [
                *EARLY_FEEDBACK,
                (5002, 20020004),
                (183350, 1803500000),
            ]:
                if failure == "active recovery" and seq == 3002:
                    with c.lock:
                        c._begin_bridge_recovery_locked("command", time.monotonic())
                receive(seq, sample)
                wait(lambda seq=seq: done.is_set() or clock.slot == seq // 2)
                if done.is_set():
                    break
                if seq == 183350 and readout_case is not None:
                    readout_case.feed(c, receive)
                    break
                time.sleep(0.016)
        require(done.wait(3), "missing exit request")

    out = Path(fixture.path).with_name("receipt.zip")

    release = threading.Event()
    released = threading.Event()

    class Brick:
        def start(self):
            if failure == "stalled probe":
                require(probing.wait(1), "missing probe")
                receive(10, 1)
                require(c.stop_event.wait(1), "confirmation did not abort")
                return
            if failure == "signal 15":
                require(
                    signal.getsignal(signal.SIGTERM) == trial.cancel,
                    "missing signal handler",
                )
                signal.raise_signal(signal.SIGTERM)
                return
            if failure == "app":
                raise OSError(failure)
            self.feeder = threading.Thread(target=app, daemon=True)
            self.feeder.start()

        def stop(self):
            if hasattr(self, "feeder"):
                self.feeder.join(4)
                require(not self.feeder.is_alive(), "feedback feeder stalled")
            if failure == "signal 2":
                require(
                    signal.getsignal(signal.SIGINT) == trial.cancel,
                    "missing interrupt handler",
                )
                signal.raise_signal(signal.SIGINT)
            if failure == "brick timeout":
                release.wait(6)
                released.set()
            if failure == "stop brick":
                raise OSError(failure)

    brick = Brick()
    if framework is not None:
        application, peripherals, check = framework(brick, failure)
    else:
        application = NS(start_bricks=brick.start, stop_bricks=brick.stop)
        peripherals = NS(
            reset=lambda: None,
            stop_all_once=lambda: (
                [1] if failure == "peripheral release incomplete" else []
            ),
        )

        def check(*, stopped):
            pass

    trial = life.Trial(
        fixture.path,
        out,
        lambda: fixture.board.boot,
        done.set,
        peripherals=peripherals,
        check_app=check,
        **options,
    )

    if framework is None:
        trial.watch = life.LifecycleLog(
            NS(logger=LocalLogger("App")), NS(logger=LocalLogger("Peripherals"))
        )

    class Policy(threading.Thread):
        def start(self):
            super().start()
            if failure == "worker":
                raise OSError("worker")

    scope = dict(
        threading=NS(Thread=Policy),
        controller=c,
        idle_clock=clock,
        bridge=c.bridge,
        App=application,
        _m2_trial=trial,
        **services,
    )
    previous = [signal.getsignal(n) for n in (signal.SIGTERM, signal.SIGINT)]
    code = lib.launcher.decode()
    code = code[code.index("worker = threading.Thread(target=controller.run") :]
    try:
        with patch.dict(sys.modules, {"msgpack": msgpack}):
            try:
                exec(compile(code, "<pinned owner>", "exec"), scope)  # noqa: S102 - pinned service tail only
            except Exception as error:
                if failure == "stalled probe":
                    errors = getattr(
                        error,
                        "exceptions",
                        (error, *getattr(error, "shutdown_errors", ())),
                    )
                    require(
                        str(errors[0]) == "stopped during capture"
                        and str(errors[1]) == "recovery shutdown timeout"
                        and all(isinstance(e, TimeoutError) for e in errors[1:]),
                        "wrong probe fault",
                    )
                    require(
                        recovery.thread.is_alive()
                        and calls[-1] == "disconnect"
                        and log.drain.drained.is_set(),
                        "cleanup blocked",
                    )
                    probe_resume.set()
                    recovery.thread.join(1)
                    require(calls.count("connect") == 1, "reconnect after cancellation")
                elif failure == "brick timeout":
                    require(
                        "exceeded the shutdown budget" in str(error),
                        "unrelated timeout",
                    )
                    release.set()
                    require(released.wait(1), "abandoned test worker")
                elif failure == "peripheral exception":
                    require(
                        "Failed to release peripheral" in str(error),
                        "wrong peripheral failure",
                    )
                elif failure == "active recovery":
                    require(
                        str(error)
                        in (
                            "recovery during diagnostic",
                            "stopped during capture",
                            "worker unavailable",
                        ),
                        str(error),
                    )
                    require(
                        frames == [(21, EARLY_FEEDBACK[0][1]), (22, 0)] and not fixture.board.packets,
                        "recovery retried",
                    )
                elif failure == "startup":
                    require(
                        str(error) == "MCU startup changed before dispatch", str(error)
                    )
                elif failure == "version":
                    require("wrong MCU" in str(error), "wrong failure")
                elif failure == "disconnect":
                    require("disconnected" in str(error), "wrong failure")
                elif not failure or str(error) != failure:
                    raise
            else:
                require(not failure, "missed fault")
        require(
            previous == [signal.getsignal(n) for n in (signal.SIGTERM, signal.SIGINT)],
            "handler leak",
        )
        require(
            all(trial.watch not in source.handlers for source in trial.watch.sources),
            "handler retained",
        )
        for f in server:
            f.result(1)
        require(out.exists() == (not failure), "wrong receipt")
        require(
            not mouth_path.exists()
            and (mouth.socket is None or mouth.socket.fileno() == -1),
            "mouth leak",
        )
        require(
            calls.count("terminal") == 1 and calls[-1] == "disconnect", "wrong stop"
        )
        require(
            not any(v == "pulse" for v in calls[calls.index("terminal") :]),
            "late pulse",
        )
        if failure in (
            "startup",
            "version",
            "app",
            "worker",
            "clock",
            "stalled probe",
            *services,
        ):
            require(frames == [(21, 0)], "sent before binding")
        require(log.drain.drained.is_set() and not log.file.emit_failures, "log error")
        threads = [
            clock.thread,
            scope["worker"],
            log.writer,
            trial.thread,
            *(s.thread for s in services.values()),
        ]
        require(not any(t and t.is_alive() for t in threads), "thread leak")
        require(
            not clock.error and not tape.error and not c.last_error, "controller error"
        )
        states = []
        if link:
            require(stats.call.call_count == 1, "unexpected stats query")
            if not failure:
                sidecar = out.with_suffix(".router")
                args = out, sidecar, trial.capture.tag.hex, fixture.board.boot
                kw = {"startup": expected, "before": before}
                if boot_probe is not None:
                    kw["preflight"] = boot_probe.original
                stats.call.return_value = sample(410000) | {
                    "m2_ack_v2": sparse(410000, range(20, 26 if lost else 25))
                }
                if router_restart:
                    stats.call.return_value["m2_pair_v1"]["run"] = "B" * 26
                    with fixture.assertRaisesRegex(ValueError, "Router process"):
                        archive.collect(stats, *args, **kw)
                    require(out.exists() and not sidecar.exists(), "mixed archive")
                else:
                    digest = archive.collect(stats, *args, **kw)
                    report = archive.review(*args, **kw, digest=digest)
                    require(
                        report["router_history_header_checked"]
                        == (boot_probe is not None),
                        "wrong history proof",
                    )
                    if boot_probe is not None:
                        boot_probe.review(args, kw, digest)
                    states = [row["state"] for row in report["router_waiting"]]
                    expected_states = ["sent", "unknown"] + (["sent", "sent"] if lost else [])
                    require(states == expected_states, f"wrong retry history {states}")
                    if slot_fault == "empty":
                        require(report["slot_drain"]["status"] == "no_snapshot", "unexpected terminal")
                    else:
                        require(report["terminal_observation"]["adopted"], "terminal absent")
                require(stats.call.call_count == 2, "extra stats queries")
        print(
            json.dumps(
                {
                    "fault": "Router restart" if router_restart else failure,
                    **({"router": states} if link else {}),
                    "commands": frames,
                    "pages": len(fixture.board.packets),
                    "receipt": out.exists(),
                    "calls": calls,
                }
            ),
            flush=True,
        )
    finally:
        if readout_case is not None and not failure:
            readout_case.audit(calls, frames, out.exists())
        require(tape.collection_event not in gc.callbacks, "recorder still registered")
        fixture.doCleanups()


if __name__ == "__main__":
    with ExitStack() as stack:
        lib = shadow.runtime(stack, Path(sys.argv[1]), owner=True)
        if sys.argv[2:] == ["--link"]:
            for case in ("", "startup", "disconnect", "signal 15", "close voice"):
                exercise(lib, case, link=True)
            exercise(lib, "", link=True, router_restart=True)
            sys.exit(0)
        for case in (
            "",
            "version",
            "disconnect",
            "app",
            "clock",
            "worker",
            "bridge_recovery",
            "avoidance",
            "ipc",
            "mouth_receiver",
            "access",
            "voice",
            "close voice",
            "stalled probe",
            "active recovery",
            "signal 15",
            "signal 2",
            "stop brick",
            "peripheral release incomplete",
        ):
            exercise(lib, case)
