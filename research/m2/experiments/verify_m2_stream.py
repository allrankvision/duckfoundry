"""Local, limitable duplex DISARM regression for the archived rt02 communication stack.

Requires a local socketpair relay and byte pacer. Does not start a board service,
use a physical port or launch the host application. The optional shadow
workload loads the control libraries. There are no sensor or actuator tasks.
"""

import argparse
import contextlib
import csv
import hashlib
import json
import os
import shutil
import socket
import struct
import subprocess
import sys
import tarfile
import tempfile
import threading
import time
import uuid
from collections import deque
from pathlib import Path
from types import SimpleNamespace as NS

import m2_capture_reader as binding
import m2_cpu_load
import m2_dispatch_trace
import m2_gap_trace
import m2_host_timing as host
import m2_incident_trace
import m2_pool_trace
import m2_shadow_events
import m2_shadow_load as shadow
import m2_stream_buffer
import verify_m2_routes as unit

HERE = Path(__file__).resolve().parent
RUNS = HERE.parent / "runs"
ARCHIVE = RUNS / "m2-controller-20261219-p0-rt02/probe01"
WIRE = ARCHIVE / "release.tar.gz"
WHEEL = (
    RUNS / "m2-goal-p0batchclient-20261220/arduino_router_bridge-0.5.0-py3-none-any.whl"
)
if not __debug__:
    raise RuntimeError("assertions required")


def build(
    base,
    *,
    incident=False,
    pooled=False,
    retry_trace=False,
    ack_trace=False,
    segment_trace=False,
    share_tail=False,
    decode_trace=False,
):
    # Reuse the kernel stand-ins and the original callback/command-take extractor.
    # Only change the virtual microsecond clock to elapsed host time.
    with tempfile.TemporaryDirectory(dir=base) as folder:
        out = Path(folder)
        sketch = out / "inputs"
        observer = m2_incident_trace if incident else unit.routes
        if pooled:
            observer = m2_pool_trace
        observer.stage(ARCHIVE / "sketch", sketch)
        ino = (sketch / "sketch.ino").read_text()
        seat = (sketch / "measured_seat_session.h").read_text()
        shell = (HERE / "verify_m2_routes.cpp").read_text().split("struct Peer :")[0]
        shell = unit.routes.replace(
            shell,
            "uint32_t micros(){return now*1000;}",
            """
#include <chrono>
const auto zero = std::chrono::steady_clock::now();
uint32_t micros(){
    return std::chrono::duration_cast<std::chrono::microseconds>(
        std::chrono::steady_clock::now()-zero).count();
}""",
        )
        shell = unit.routes.replace(
            shell, "namespace m2rt { uint32_t pendingCount=0; }", ""
        )
        shell = unit.routes.replace(
            shell,
            "m2consume::Log consumeLog;",
            seat[
                seat.index("namespace m2link {") : seat.index(
                    "\n}", seat.index("static uint32_t readLocalResult(")
                )
                + 2
            ],
        )
        take = ino[
            ino.index("    CommandPacket cmd;\n    uint32_t commandRxUs") : ino.index(
                "    if (got && cmd.mode == DISARM) {",
                ino.index("    CommandPacket cmd;\n    uint32_t commandRxUs"),
            )
        ]
        take += ino[
            ino.index(
                "    if (got && cmd.mode == DISARM) {\n      acceptedSeq="
            ) : ino.index(
                "    setTorqueEnable(false);",
                ino.index("    if (got && cmd.mode == DISARM) {\n      acceptedSeq="),
            )
        ]
        (out / "take.inc").write_text(take)
        if incident:
            shell += '\n#include "m2_disarm_bus.h"\n'
        shell += ino[
            ino.index("static_assert(m2capture::Offset") : ino.index(
                "static void receiveCommand("
            )
        ]
        shell += ino[
            ino.index("struct StateDelivery") : ino.index(
                "static void reportTask(", ino.index("struct StateDelivery")
            )
        ]
        if retry_trace:
            shell += "\n#define M2_RETRY_TRACE 1\n"
        if ack_trace:
            shell += "\n#define M2_ACK_TRACE 1\n"
        if segment_trace:
            import m2_link_observe
            import m2_link_reader
            import m2_segment_board as segments

            candidate = out / "startup"
            source, _ = m2_link_observe.stage(ARCHIVE / "sketch", candidate)
            assert source.encode() == m2_link_reader.STAMP
            actual = (candidate / "sketch.ino").read_text()
            # Run the candidate serializer, with the simulator's existing bind guard.
            reply = actual[
                actual.index('#include "m2_terminal_boot.h"') : actual.index(
                    '#include "m2_retry_board.h"'
                )
            ]
            shutil.copyfile(
                candidate / "m2_terminal_boot.h", out / "m2_terminal_boot.h"
            )
            shell = unit.routes.replace(
                shell, "static uint32_t bindCapture(", "static uint32_t bindOnce("
            )
            shell += "\n#define M2_SEGMENTS 1\n" + segments.gates.DECLARE + "\n" + reply
        if decode_trace:
            shutil.copyfile(HERE / "m2_stream_tools/decode.h", out / "decode_trace.h")
            shell = unit.routes.replace(
                shell, '#include "bridge.h"',
                '#define M2_TRACE_DECODE 1\n#include "decode_trace.h"\n#include "bridge.h"',
            )
        if share_tail:
            shell += "\n#define M2_SHARE_TAIL 1\n"
        (out / "stream.inc").write_text(shell)
        send = ino[
            ino.index(
                "    uint8_t reason = 0;", ino.index("struct StateDelivery")
            ) : ino.index("    bool accepted=rtSend(0,")
        ]
        send = unit.routes.replace(
            send,
            "        ok=Bridge.tryNotify(",
            "        beforeWrite(bootReportSeq,channel,attempts,attemptUs);\n        ok=Bridge.tryNotify(",
        )
        send = unit.routes.replace(
            send,
            "        if(m2rt::recording)\n",
            r"""        fprintf(events,",%u,%u,%u\n",reason,packet[1],micros());
        if(m2rt::recording)
""",
        )
        if segment_trace:
            send = segments.send(segments.gates.patch_send(send))
        if share_tail:
            send = unit.routes.replace(
                send, "if(reason==3) k_msleep(1);",
                """if(reason==3) {
            if (lastWaitUs && m2rt::recording && channel==0 && attempts==3) {
                ++lastWaitCalls;
                std::this_thread::sleep_for(std::chrono::microseconds(lastWaitUs));
                pump();
            } else k_msleep(1);
        }""",
            )
        if retry_trace:
            from m2_retry_trace import instrument

            send = instrument(send)
        (out / "send.inc").write_text(send)
        exe = unit.build(
            out,
            ARCHIVE / "sketch",
            True,
            unit.DEPS,
            driver=HERE / "m2_stream.cpp",
            incident=incident,
            pooled=pooled,
            ack_trace=ack_trace,
            segment_trace=segment_trace,
            share_tail=share_tail,
            decode_trace=decode_trace,
        )
        shutil.copy2(exe, base / "peer")


def libraries():
    from pip._vendor import msgpack

    assert (
        hashlib.sha256(WHEEL.read_bytes()).hexdigest()
        == "b7d280d239d471d7b28d5690467129dd0bc0b74177b25c505d565b8c980c991b"
    )
    sys.path.insert(0, str(WHEEL) + "/arduino")
    sys.modules.setdefault("msgpack", msgpack)
    from router_bridge import Bridge

    with tarfile.open(WIRE, "r:gz") as bundle:
        source = bundle.extractfile("./python/wire.py").read()
    assert (
        hashlib.sha256(source).hexdigest()
        == "491168fe497ce11d569d0b5a7f333f2569e00c279ec51ef108c321a57acf965a"
    )
    env = {"time": time, "threading": threading, "FEEDBACK_HOLD_S": 0.15}
    exec(compile(source, "<rt02 wire.py>", "exec"), env)  # noqa: S102 - pinned offline codec
    return Bridge, env


AUX = {
    "duck_boot_survey": 244,
    "duck_boot_error": 218,
    "duck_reply_origin": 152,
    "duck_boot_settings": 216,
    "duck_pair": 248,
    "duck_raw": 38,
    "duck_diagnostics": 108,
    "duck_voltage": 29,
    "duck_boot_pd": 32,
}


def observe_stop(source):
    """Add monotonic stamps to the pinned method, leaving its lock and I/O intact."""
    text = host.method(source, "Controller", "stop")
    text = host.change(text, "stop(self):", "stop(self, trace, log):")
    text = host.change(
        text,
        "self.stop_event.set()",
        """log.requested = time.monotonic_ns()
        self.stop_event.set()
        log.signalled = time.monotonic_ns()
        nested = self.lock._is_owned()""",
    )
    text = host.change(
        text,
        "with self.lock:",
        """with self.lock:
            log.acquired = time.monotonic_ns()
            pending = self.arm_pending""",
    )
    text = host.change(
        text,
        "self.seq += 1",
        """self.seq += 1
            log.begin = time.monotonic_ns()""",
    )
    return (
        text
        + """
            log.end = time.monotonic_ns()
            log.notified(self, trace.count, previous, pending, nested)
            log.low = time.monotonic_ns()
        log.returned = time.monotonic_ns()"""
    )


def host_setup(bridge, env, load=None):
    lock = threading.RLock()
    # The first physical-format frame authorizes a *diagnostic* bind only.
    # Start instrumented RX and the original dispatcher after that bind.
    sink = NS()

    class Recorder:
        ns = staticmethod(time.monotonic_ns)

        @staticmethod
        def visit(*args):
            return sink.trace.visit(*args)

    plain, _ = host.load_methods(ARCHIVE / "host", "rt02", env)
    events = Recorder()
    receiver, timer = host.load_methods(ARCHIVE / "host", "rt02", env, events)
    ctrl = (ARCHIVE / "host/controller.py").read_bytes()
    assert hashlib.sha256(ctrl).hexdigest() == host.PINS["rt02"][0]
    exec(compile(observe_stop(ctrl.decode()), "<stop>", "exec"), env)  # noqa: S102 - pinned stop method only
    if load:
        workload = load(receiver.receive, timer.dispatch, env["stop"])
        sink.workload = workload
        return workload.c, workload.clock, sink, plain
    c = receiver()
    c.__dict__.update(
        lock=lock,
        feedback=None,
        mode="shadow",
        arm_pending=False,
        stop_event=threading.Event(),
        twist=(0, 0, 0),
        _imu_job={"active": False},
        filter=NS(
            update=lambda *a, **kw: {
                "imu_fusion_updated": False,
                "imu_fusion_ready": False,
            },
            correct_imu=lambda a, b: (a, b),
        ),
        _imu_record=None,
        _imu_source_us=None,
        _servo_feedback_history=[],
        stall=NS(phase="idle", last_sample=None),
        servo_feedback_log=None,
        trace_events=[],
        trace_epoch=1,
        received=0,
        rx_times=[],
        rx_intervals=[],
        _check_roller_glide_locked=lambda now: None,
        gaps=0,
        feedback_gaps=[],
        bad_frames=0,
        loop_missed=0,
        seq=0,
        sent=0,
        bridge=bridge,
        _command_tx_at=None,
        rx_time=0.0,
        generation=0,
        policy=NS(default_deg=[0.0] * 15),
        _cancel_actions_locked=lambda: None,
    )
    clock = timer(c)
    return c, clock, sink, plain


def space_idle(clock, controller, policy, delay_ms):
    """Local single sender only. Keep the original decision gate and stop path."""
    dispatch = clock.dispatch
    send = controller._send_motion_locked
    log = {"policy": policy, "delay_ms": delay_ms, "pause": [], "returns": []}
    sent = False
    due = 0

    def periodic(fb, mode, targets):
        nonlocal sent
        if mode == 0 and fb is not None and 3032 <= fb.seq <= 3063 and not log["pause"]:
            start = time.monotonic_ns()
            if delay_ms:
                time.sleep(delay_ms / 1000)
            log["pause"] = [fb.seq, start, time.monotonic_ns()]
        result = send(fb, mode, targets)
        sent = True
        return result

    def spaced(requested):
        nonlocal sent, due
        remaining = due - time.monotonic_ns()
        if remaining > 0:
            return remaining
        sent = False
        wait = dispatch(requested)
        if sent:
            finished = time.monotonic_ns()
            log["returns"].append(finished)
            if policy == "return":
                due = finished + 14_000_000
        return wait

    controller._send_motion_locked = periodic
    clock.dispatch = spaced
    return log


def prewrite_trial(clock, policy, delay_ms):
    """One simulated periodic decision, before sequence allocation or encoding.

    Retain the lock and the same sample. The stop method never calls ready.
    This deliberately models a stall inside the lock, not a socket timeout.
    """
    ready = clock.ready
    log = {"policy": policy, "delay_ms": delay_ms}

    def observed(now):
        fb = ready(now)
        if (fb is None or now < clock.next_ns or "source" in log
                or not 3032 <= fb.seq <= 3063):
            return fb
        start = time.monotonic_ns()
        if delay_ms:
            time.sleep(delay_ms / 1000)
        check = time.monotonic_ns()
        selected = ready(check) if policy == "recheck" else fb
        assert selected is None or selected is fb
        log.update(source=fb.seq, decision=now, start=start, check=check,
                   rejected=selected is None)
        return selected

    clock.ready = observed
    return log


def gate_idle_echo(clock, controller):
    """Synthetic DISARM heartbeat only. Never enter the terminal stop path."""
    ready = clock.ready

    def observed(now):
        fb = ready(now)
        if fb is not None and fb.command_seq != controller.seq:
            return None
        return fb

    clock.ready = observed


def stop_process(proc):
    if proc.poll() is None:
        proc.terminate()
        try:
            proc.wait(timeout=2)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait(timeout=2)


def check_peer(path, rows, terminal):
    """Compare every simulated callback, including the final source-zero stop."""
    events = deque(maxlen=4)
    registered = deque(maxlen=2)
    sent = iter((r.command, r.sample_us) for r in rows if r.outcome == host.SENT)
    taken = None
    rx_us = seq = sample = pending = 0
    terminal_seen = False
    with path.open(newline="") as source:
        for event in csv.reader(source):
            events.append(event)
            if event[0] == "registered":
                registered.append(event)
            elif event[0] == "stop":
                assert taken is None
                taken = event
            elif event[0] == "rx":
                assert not terminal_seen
                rx_us, seq, sample, pending = map(int, event[1:])
                if sample:
                    assert next(sent, None) == (seq, sample)
                else:
                    assert seq == terminal.command and next(sent, None) is None
                    terminal_seen = True
    assert terminal_seen and taken is not None and len(events) >= 3
    assert events[-2][0] == "stop" and events[-1][0] == "summary"
    take_us, seq, batch = map(int, taken[1:])
    assert seq == terminal.command and batch == pending + 1 and rx_us <= take_us
    # A route refresh can finish between the final callback and the next
    # control tick. Never skip a tick, a restart, or any other record.
    if events[-3][0] == "registered":
        assert len(events) == 4 and events[-4][0] == "rx"
        stamp, since_ms, reconnects = map(int, events[-3][1:])
        assert (
            rx_us <= stamp <= take_us
            and 0 < since_ms * 1000 <= stamp
            and not reconnects
        )
        assert (
            len(registered) == 2
            and 0 < int(registered[0][2]) < since_ms
            and int(registered[0][3]) == 0
        )
    else:
        assert events[-3][0] == "rx"
    return {"rx_us": rx_us, "take_us": take_us, "batch": batch}


class StartupCapture(binding.Capture):
    """Check M2I2 over the real RPC channel before the simulator's legacy pages."""

    @property
    def rpc(self):
        client = super().rpc
        if client.seq:
            return client
        return self

    def call(self, method, arg, *, timeout):
        client = super().rpc
        assert client.seq == 0 and method == "duck_m2_tag"
        client.stamped = True
        client.segment_start = binding.readout.segments().OFFSET
        client.with_stages = "link"
        try:
            self.startup_reply = client.call(method, arg, timeout=timeout)
        finally:
            client.stamped = False
            client.segment_start = None
            client.with_stages = False
        # Only the small simulated page set follows. Never change production readers.
        return binding.MAGIC


def run(base, args, Bridge, env, rate, case, lib=None):
    out = base / f"{rate}-{case}"
    out.mkdir()
    clocks = {}
    trace = {}
    errors = []
    tail_callbacks = []
    pair_callbacks = []
    packed_frames = 100 * (args.sustain + 90) if args.packed_trace else 0
    if packed_frames:
        handlers = m2_stream_buffer.Rows(packed_frames, "<IIQQ")
        aux = m2_stream_buffer.Rows(packed_frames, "<QBH", AUX)
    else:
        aux = []
        handlers = []
    method = "dqs" if args.short_state else "duck_state"
    early, past = threading.Event(), threading.Event()
    gate = threading.Lock()
    status = "idle"
    with contextlib.ExitStack() as stack:

        def child(name, argv, a, b, **kw):
            log = stack.enter_context((out / (name + ".log")).open("wb"))
            p = subprocess.Popen(argv, stdin=a, stdout=b, stderr=log, **kw)
            stack.callback(stop_process, p)
            return p

        path = stack.enter_context(tempfile.TemporaryDirectory(dir="/tmp")) + "/router"
        a, b = socket.socketpair()
        d, e = socket.socketpair()
        for sock in (a, b, d, e):
            stack.enter_context(sock)
        relay_args = [args.relay.resolve(), path, str(rate)]
        pace_args = [args.pace.resolve(), str(rate)]
        trigger = -1
        relay_fds = pace_fds = ()
        relay_env = os.environ.copy()
        relay_env["M2_PRIVATE_ROUTE_TRACE"] = "1" if args.pick_order else "0"
        relay_env["M2_PRIVATE_SHORT"] = "1" if args.segment_refresh else "0"
        relay_env.pop("M2_PRIVATE_ACK_PULSE", None)
        watch = m2_gap_trace.Watch(stack, out) if args.gap_trace else None
        if args.isolate:
            stall = 0 if case == "baseline" else args.hold_ms
            pace_args += ["0"] * 4
            if case in ("up", "down", "router", "preread", "ackwrite"):
                reader, trigger = os.pipe()
                stack.callback(os.close, reader)
                stack.callback(os.close, trigger)
                if case == "ackwrite":
                    os.set_blocking(reader, False)
                    relay_fds = (reader,)
                    relay_env["M2_PRIVATE_ACK_PULSE"] = f"{reader},{stall}"
                elif case == "router":
                    relay_fds = (reader,)
                    relay_args += [str(reader), str(stall)]
                else:
                    pace_fds = (reader,)
                    direction = {"up": 1, "down": 0, "preread": 2}[case]
                    pace_args += [str(reader), str(direction), str(stall)]
            pace_args.append("trace")
            if args.ingress:
                pace_args.append("--ingress")
            if watch:
                pace_args.extend(watch.args("pace"))
                pace_fds += (watch.reader["pace"],)
        else:
            down = case.startswith("down")
            up = case.startswith("up")
            stall = int(case[4:] if down else case[2:]) if down or up else 0
            pause = [args.at, stall, 0, 0] if down else [0, 0, args.at, stall]
            pace_args += list(map(str, pause))
        if args.router_pair:
            relay_env["M2_LOCAL_LINK_STATS"] = "1"
            relay_env["M2_LOCAL_ACK_TIMING"] = "1" if args.router_timing else "0"
            relay_env["M2_LOCAL_ACK_HISTORY"] = "1" if args.router_history else "0"
            relay_args = [
                args.relay.resolve(),
                "--unix-port",
                path,
                "--serial-port",
                path + ".simulated",
                "--serial-protocol",
                "reliable",
                "--serial-max-baudrate",
                str(rate),
            ]
        child("router", relay_args, a, a, pass_fds=relay_fds, env=relay_env)
        clocks["pace"] = time.monotonic_ns()
        pacer = child("pace", pace_args, b, d, pass_fds=pace_fds)
        rd, wr = os.pipe()
        stack.callback(os.close, wr)
        probe_args = (
            [
                method,
                str(args.trigger),
                str(stall if case in ("link", "peerread") else 0),
                str(trigger),
            ]
            if args.isolate
            else []
        )
        if lib:
            probe_args.append("shadow")
        if args.sustain:
            probe_args.extend(["--sustain", str(args.sustain)])
        if args.sensor_replay:
            samples = shadow.sample_block()
            (out / "sensors.bin").write_bytes(samples)
            probe_args.append(out / "sensors.bin")
        if args.ingress:
            probe_args.extend(
                [
                    "--ingress",
                    out / "ingress.csv",
                    str(stall if case == "postmain" else 0),
                    str(stall if case == "prewrite" else 0),
                    str(int(args.flush_main)),
                ]
            )
        peer_fds = (rd, trigger) if trigger >= 0 else (rd,)
        if watch:
            probe_args.extend(watch.args("peer"))
            peer_fds += (watch.reader["peer"],)
        if args.segment_trace:
            # A simulated boot input fixed before the host generates its trial tag.
            (out / "startup.bin").write_bytes(os.urandom(32))
        try:
            peer = child(
                "peer",
                [
                    args.peer.resolve(),
                    str(rate),
                    str(rd),
                    out / "board.bin",
                    out / "mcu.csv",
                    *probe_args,
                ],
                e,
                e,
                pass_fds=peer_fds,
                env=dict(
                    os.environ,
                    M2_PRIVATE_DIAGNOSTIC_SLOT=str(args.diagnostic_slot or ""),
                    M2_PRIVATE_PAIR_POLICY=getattr(args, "pair_policy", ""),
                    M2_PRIVATE_LAST_WAIT=str(getattr(args, "last_wait_us", 0)),
                    M2_PRIVATE_OPEN_TAIL="0" if args.tail_policy in ("separate", "pressure") else "1",
                    M2_PRIVATE_FULL_TAIL="1" if args.full_tail else "0",
                    M2_PRIVATE_DISPATCH_LEAD=str(args.dispatch_lead),
                    M2_PRIVATE_PAUSE_REPORT=str(args.pause_report),
                    M2_PRIVATE_PICK_ORDER=args.pick_order or "",
                    M2_PRIVATE_RX_ONLY="1" if case == "peerread" else "0",
                ),
            )
        finally:
            os.close(rd)
        for sock in (a, b, d, e):
            sock.close()
        start = time.monotonic()
        while not (out / "peer.log").read_text().startswith("READY"):
            assert time.monotonic() - start < 4 and peer.poll() is None, (
                "peer not ready"
            )
            time.sleep(0.002)
        bridge = Bridge("unix://" + path)
        if args.queue_trace:
            queue_rows = m2_dispatch_trace.observe(
                bridge,
                method,
                last=190000 if args.sustain else 3063,
                watch=watch,
                packed=m2_stream_buffer.Submissions(method, packed_frames)
                if packed_frames
                else None,
            )
        stack.callback(bridge.disconnect)
        assert bridge.connect(timeout=1)
        observer = bridge
        if args.observer_process:
            import m2_stream_observer

            app_transport = bridge._connection._transport
            observer = m2_stream_observer.Observer(
                stack, path, args.observer_process, stop_process
            )
        elif args.router_observer:
            observer = Bridge("unix://" + path)
            stack.callback(observer.disconnect)
            assert observer.connect(timeout=1)
            app_transport = bridge._connection._transport
            stats_transport = observer._connection._transport
            assert app_transport is not stats_transport
            assert app_transport._sock.fileno() != stats_transport._sock.fileno()
        if args.socket_trace:
            from m2_socket_trace import Writes

            transport = bridge._connection._transport
            writes = Writes(transport._sock)
            transport._sock = writes

        def load(rx, tx, stop):
            return shadow.Workload(
                stack,
                lib,
                bridge,
                rx,
                tx,
                stop,
                case,
                args.trigger,
                stall,
                packed_cycles=packed_frames // 2,
            )

        c, clock, sink, plain = host_setup(bridge, env, load if lib else None)

        if args.prewrite:
            prewrite = prewrite_trial(clock, args.prewrite, args.notify_delay_ms)
        if args.spacing:
            spacing = space_idle(clock, c, args.spacing, args.notify_delay_ms)
        if args.echo_gate:
            gate_idle_echo(clock, c)
        if args.sustain:
            c.trace_events = m2_shadow_events.Events(
                c.trace_events, 50 * (args.sustain + 90)
            )

        def receive(data):
            with gate:
                if c.stop_event.is_set():
                    return
                try:
                    if args.isolate:
                        entered = time.monotonic_ns()
                        seq, sample = struct.unpack_from("<II", data, 8)
                        assert data[:4] == b"DQS2"
                        if case == "handler" and seq == args.trigger:
                            time.sleep(stall / 1000)
                        if case in ("rx_cpu", "locked_cpu") and seq == args.trigger:
                            assert sink.workload.cpu_pulse is None
                            sink.workload.cpu_pulse = m2_cpu_load.pulse(
                                case, c, seq, stall
                            )
                        handlers.append((seq, sample, entered, time.monotonic_ns()))
                    if hasattr(sink, "trace"):
                        c.receive(data)
                    else:
                        plain.receive(c, data)
                    assert c.feedback and not c.feedback.enabled
                    if args.sensor_replay and 3000 <= c.feedback.seq <= 3063:
                        start = (c.feedback.seq - 3000) * shadow.SENSORS.size
                        assert (
                            data[48:120] == samples[start : start + shadow.SENSORS.size]
                        )
                        assert not any(data[120:240])
                    elif lib:
                        assert c.feedback.acc == (0.0, 0.0, -9.8)
                    (past if c.feedback.seq >= 183350 else early).set()
                except Exception as exc:  # noqa: BLE001 - propagate callback failures to driver
                    errors.append(str(exc))

        def handler(name):
            def receive_aux(data):
                if len(data) != AUX[name]:
                    errors.append(name)
                aux.append((time.monotonic_ns(), name, len(data)))
                if args.share_tail and name == "duck_diagnostics":
                    tail_callbacks.append((struct.unpack_from("<I", data)[0], data.hex()))
                if getattr(args, "pair_policy", "") and name == "duck_pair":
                    pair_callbacks.append(data.hex())
                if lib:
                    try:
                        sink.workload.aux[name.removeprefix("duck_")](data)
                    except Exception as exc:  # noqa: BLE001 - propagate to the driver
                        errors.append((name, str(exc)))

            return receive_aux

        bridge.provide(method, receive)
        for name in AUX:
            bridge.provide(name, handler(name))
        worker = threading.Thread(target=clock.worker, daemon=True)
        clocks["start"] = time.monotonic_ns()
        os.write(wr, b"G")
        assert early.wait(1), errors[:3]
        if args.segment_refresh:
            time.sleep(0.88)
        if args.segment_warmup:
            # Start after the periodic registration so it does not split the window.
            time.sleep(1.15)
        if args.router_pair:
            import m2_router_pair

            if args.router_history:
                import m2_router_timing

                initial_stats = m2_router_timing.preflight(observer)
            else:
                initial_stats = m2_router_pair.read(bridge)
            (out / "before.json").write_text(json.dumps(initial_stats))
        boot = str(uuid.uuid4())
        with (StartupCapture if args.segment_trace else binding.Capture)(
            c,
            time.monotonic,
            lambda: boot,
            capacity=524288 if args.sustain else 12000,
            readout_path=path,
            with_incident=args.incident,
        ) as capture:
            if args.segment_trace:
                seed = (out / "startup.bin").read_bytes()
                assert capture.startup_reply[84:] == seed[:16] != capture.tag.bytes
                (out / "binding.bin").write_bytes(capture.startup_reply)
            shutdown = capture.trace.expect_stop()

            def stop():
                # No RX gate, readout completion, worker join or recorder lock
                # ahead of the original signal and controller lock.
                clocks["stop"] = time.monotonic_ns()
                if lib:
                    c.stop()
                else:
                    env["stop"](c, capture.trace, shutdown)
                clocks["returned"] = time.monotonic_ns()

            if args.late_dispatch:
                park, parked, release = (threading.Event() for _ in range(3))
                clear = clock.event.clear

                def paused_clear():
                    clear()
                    if park.is_set():
                        parked.set()
                        assert release.wait(2)

                clock.event.clear = paused_clear
                stack.callback(release.set)
            if args.stop_page:
                client = capture.rpc
                wait = client._wait

                def interrupt(end, write):
                    if (
                        not write
                        and client.seq == args.stop_page + 1
                        and "stop" not in clocks
                    ):
                        stop()  # request sent, response not yet consumed
                    wait(end, write)

                client._wait = interrupt
            with gate:
                sink.trace = capture.trace
                c._m2_idle_clock = clock
                worker.start()
                stack.callback(worker.join, 1)
                stack.callback(c.stop_event.set)
                if lib:
                    sink.workload.start(stack, capture.trace, shutdown)
                os.write(wr, b"S")
            if args.sustain:
                # The full peer advances every tick including startup. It
                # closes the window from its own elapsed clock, not ours.
                deadline = time.monotonic() + args.sustain + 48
                while not (out / "board.bin").exists():
                    if (
                        errors
                        or peer.poll() is not None
                        or time.monotonic() >= deadline
                    ):
                        raise RuntimeError(("sustained peer not ready", errors[:3]))
                    time.sleep(0.1)
                time.sleep(0.10)
                if args.sustain == 1800:
                    assert past.wait(10), errors[:3]
            else:
                assert past.wait(2), errors[:3]
            # Begin the overlapping read a little before the one-second refresh.
            time.sleep(
                max(0, (clocks["start"] + 735000000 - time.monotonic_ns()) / 1e9)
            )
            clocks["read"] = time.monotonic_ns()
            if case != "idle":
                try:
                    row = capture.collect(
                        paged=True, trace=trace, diagnostic=args.pool_diagnostic
                    )
                except (RuntimeError, TimeoutError, ConnectionError, ValueError) as exc:
                    assert not hasattr(capture, "_board")
                    status = type(exc).__name__ + ": " + str(exc)
                else:
                    if args.pool_diagnostic:
                        assert not hasattr(capture, "_board")
                        assert row["decoded"]["link_baud"] == rate
                        assert row["decoded"]["tag"] == capture.tag.hex
                        assert row["eligible_for_acceptance"] is False
                        status = "diagnostic"
                    else:
                        blocks = [
                            row["rt"],
                            row["words"],
                            row["consume"]["words"],
                            row["capture"]["words"],
                        ]
                        if args.incident:
                            blocks.append(row["incident"]["words"])
                        (out / "blocks.json").write_text(json.dumps(blocks))
                        assert row["capture"]["link_baud"] == rate
                        assert not row["capture"]["eligible_for_acceptance"]
                        status = "complete"
            clocks["end"] = time.monotonic_ns()
            if args.router_pair:
                if args.router_timing:
                    import m2_router_timing

                    final_stats = m2_router_timing.read(bridge)
                    m2_router_pair.bracket(initial_stats, final_stats)
                    timing = final_stats.pop("m2_ack_v1")
                    assert type(timing) is bytes and 64 < len(timing) <= 65600
                    (out / "router.bin").write_bytes(timing)
                    if args.router_history:
                        assert status == "complete"
                        seg = (out / "board.bin.segments").read_bytes()
                        attempts = binding.decode_segments(
                            struct.unpack(f"<{len(seg) // 4}I", seg),
                            blocks[1],
                            blocks[0],
                            blocks[3],
                            capture.tag.bytes,
                            seed[:16],
                            m2_router_pair.snapshot(initial_stats)[0][-1],
                        )
                        if args.observer_process == "partial":
                            try:
                                m2_router_timing.read_history(
                                    observer, initial_stats, attempts
                                )
                            except m2_stream_observer.PartialReply:
                                pass
                            else:
                                raise AssertionError("unexpected observer history")
                        else:
                            history = m2_router_timing.read_history(
                                observer, initial_stats, attempts
                            )
                            (out / "history.bin").write_bytes(history.pop("m2_ack_v2"))
                            (out / "history.json").write_text(json.dumps(history))
                        if args.router_observer:
                            if not args.observer_process:
                                assert (
                                    observer._connection._transport is stats_transport
                                )
                                observer.disconnect()
                                assert stats_transport._sock.fileno() == -1
                            closed = time.monotonic_ns()
                            time.sleep(0.08)
                            resumed = m2_router_pair.read(bridge)
                            assert bridge._connection._transport is app_transport
                            m2_router_pair.bracket(
                                final_stats
                                if args.observer_process == "partial"
                                else history,
                                resumed,
                            )
                            (out / "observer.json").write_text(
                                json.dumps(
                                    {
                                        "closed_ns": closed,
                                        "checked_ns": time.monotonic_ns(),
                                        "app_after_close": resumed,
                                        **(
                                            {"process": observer.note}
                                            if args.observer_process
                                            else {}
                                        ),
                                    }
                                )
                            )
                else:
                    final_stats = m2_router_pair.read(bridge)
                (out / "after.json").write_text(json.dumps(final_stats))
        if not args.stop_page:
            time.sleep(
                max(
                    0.08,
                    (clocks["start"] + args.ms * 1000000 - time.monotonic_ns()) / 1e9,
                )
            )
            if args.late_dispatch:
                park.set()
                assert parked.wait(1)
            if args.stop_inference:
                sink.workload.park.set()
                assert sink.workload.parked.wait(1)
            stop()
            if args.stop_inference:
                sink.workload.release.set()
            if args.late_dispatch:
                release.set()
        else:
            assert (
                "returned" in clocks and status == "RuntimeError: controller stopped"
            ), status
        with gate:
            pass  # drain an RX that passed the stop check
        assert peer.wait(timeout=3) == 0
        worker.join(1)
        assert (
            not worker.is_alive()
            and not clock.error
            and not c.bad_frames
            and not errors
        ), (clock.error, errors)
        if pacer.poll() is None:
            pacer.terminate()
        pacer.wait(timeout=2)
        if lib:
            sink.workload.finish(out)
    body = capture.trace.seal()
    if status == "diagnostic":
        frozen = (out / "board.bin").read_bytes()
        for offset, name in [(0, "rt"), (142, "words"), (3104, "marker")]:
            block = row[name]
            if struct.unpack_from(f"<{len(block)}I", frozen, 4 * offset) != tuple(
                block
            ):
                raise ValueError("M2W4 frozen copy mismatch")
        (out / "diagnostic.json").write_text(json.dumps(row, allow_nan=False))
    if status == "complete":
        raw = tuple(
            v[0] for v in struct.iter_unpack("<I", (out / "board.bin").read_bytes())
        )
        offsets = (0, 142, 1878, 3104)
        if args.incident:
            offsets += (3118,)
        assert len(raw) == (3118 + len(blocks[-1]) if args.incident else 3118)
        for index, block in zip(offsets, blocks, strict=True):
            assert raw[index : index + len(block)] == tuple(block)

    (out / "host.bin").write_bytes(body)
    if args.prewrite:
        (out / "prewrite.json").write_text(json.dumps(prewrite))
    if args.spacing:
        (out / "spacing.json").write_text(json.dumps(spacing))
    if args.packed_trace:
        handlers = m2_stream_buffer.export(handlers)
        aux = m2_stream_buffer.export(aux)
        queue_rows = m2_stream_buffer.export(queue_rows)
    if args.sustain:
        (out / "queue.json").write_text(json.dumps(queue_rows))
        (out / "end.json").write_text(
            json.dumps({"status": status, "clocks": clocks, "sustain": args.sustain})
        )
    rows = host.decode(body)
    terminal = host.Stop(*host.FOOT.unpack_from(body, len(body) - host.FOOT.size))
    assert (
        clocks["stop"] <= terminal.requested <= terminal.returned <= clocks["returned"]
    )
    peer_stop = check_peer(out / "mcu.csv", rows, terminal)
    if args.stop_inference:
        work = sink.workload
        cycle, _, begin, end, _ = work.compute[-1]
        assert begin <= clocks["stop"] <= clocks["returned"] <= end
        assert cycle == c.trace_cycle and work.observed[-1][0] < cycle
        assert not any(
            r["kind"] == "submit" and r["cycle"] == cycle for r in c.trace_events
        )
    rejected = [r.ordinal for r in rows[terminal.boundary :] if r.kind == host.TX]
    if args.late_dispatch:
        assert (
            len(rejected) == 1 and rows[rejected[0] - 1].requested >= clocks["returned"]
        )
    if status == "complete":
        receipt = capture.export(out / "verified.bin")
        assert (out / "verified.bin").read_bytes() == body
        assert not receipt["join"]["eligible_for_acceptance"]
        (out / "joint.json").write_text(json.dumps(receipt))
    if args.socket_trace:
        (out / "socket.json").write_text(json.dumps(writes.rows))
    if args.queue_trace and not args.sustain:
        (out / "queue.json").write_text(json.dumps(queue_rows))
    (out / "read.json").write_text(
        json.dumps(
            {
                **(
                    {"ingress": True, "flush_main": args.flush_main}
                    if args.ingress
                    else {}
                ),
                **({"pool_diagnostic": True} if args.pool_diagnostic else {}),
                **(
                    {
                        "segment_trace": True,
                        "handshake_trace": True,
                        "link_trace": True,
                        "startup_trace": True,
                    }
                    if args.segment_trace
                    else {}
                ),
                **({"segment_refresh_ms": 880} if args.segment_refresh else {}),
                **({"segment_warmup_ms": 1150} if args.segment_warmup else {}),
                **({"ack_trace": True} if args.ack_trace else {}),
                **({"retry_trace": True} if args.retry_trace else {}),
                **({"incident": True} if args.incident else {}),
                **({"sustain": args.sustain} if args.sustain else {}),
                **({"gap_trace": watch.report()} if watch else {}),
                **({"packed_frames": packed_frames} if packed_frames else {}),
                **({"pick_order": args.pick_order} if args.pick_order else {}),
                **({"socket_trace": True} if args.socket_trace else {}),
                **({"queue_trace": True} if args.queue_trace else {}),
                **({"shadow_load": True} if lib else {}),
                **({"sensor_replay": True} if args.sensor_replay else {}),
                **({"stop_inference": True} if args.stop_inference else {}),
                **({"echo_gate": True} if args.echo_gate else {}),
                **({"prewrite": args.prewrite} if args.prewrite else {}),
                **({"spacing": args.spacing} if args.spacing else {}),
                **(
                    {"history_preflight": True, **({} if args.observer_process == "partial" else {"router_history": True})}
                    if args.router_history
                    else {}
                ),
                **({"observer_process": args.observer_process} if args.observer_process else {}),
                **({"router_observer": True} if args.router_observer else {}),
                **({"router_timing": True} if args.router_timing else {}),
                **({"router_pair": True} if args.router_pair else {}),
                **({"diagnostic_slot": args.diagnostic_slot} if args.diagnostic_slot else {}),
                **({"pause_report": args.pause_report} if args.diagnostic_slot else {}),
                "stall_ms": stall,
                "pause_at_ms": None if args.isolate else args.at,
                "trigger_seq": args.trigger if args.isolate else None,
                # Written after the helpers have exited. A matching rate and
                # case do not identify the same byte stream or invocation.
                "trace_sha256": {
                    name: hashlib.sha256((out / name).read_bytes()).hexdigest()
                    for name in (
                        "pace.log",
                        "router.log",
                        *(
                            ("history.bin", "history.json")
                            if args.router_history and args.observer_process != "partial"
                            else ()
                        ),
                        *(("observer.json",) if args.router_observer else ()),
                        *(("router.bin",) if args.router_timing else ()),
                        *(
                            ("before.json", "after.json", "joint.json", "blocks.json")
                            if args.router_pair
                            else ()
                        ),
                        "mcu.csv",
                        "host.bin",
                        "board.bin",
                        *(("prewrite.json",) if args.prewrite else ()),
                        *(("spacing.json",) if args.spacing else ()),
                        *(
                            (
                                "board.bin.segments",
                                "board.bin.link",
                                "startup.bin",
                                "binding.bin",
                            )
                            if args.segment_trace
                            else ()
                        ),
                        *(("mcu.csv.decode",) if args.decode_trace else ()),
                        *(("mcu.csv.ack",) if args.ack_trace else ()),
                        *(("mcu.csv.retry",) if args.retry_trace else ()),
                        *(("ingress.csv",) if args.ingress else ()),
                        *(m2_gap_trace.FILES if watch else ()),
                        *(("diagnostic.json",) if status == "diagnostic" else ()),
                        *(("socket.json",) if args.socket_trace else ()),
                        *(("queue.json",) if args.queue_trace else ()),
                        *(shadow.FILES if lib else ()),
                        *(("events.bin",) if args.sustain else ()),
                        *(("sensors.bin",) if args.sensor_replay else ()),
                    )
                }
                if args.isolate or lib
                else None,
                "method": method,
                "handlers": handlers,
                "pacer_exit": pacer.returncode,
                "rate": rate,
                "case": case,
                "clocks": clocks,
                "trace": trace,
                "aux": aux,
                **({"dispatch_lead": args.dispatch_lead} if args.dispatch_lead else {}),
                **({"decode_trace": True} if args.decode_trace else {}),
                **({"tail_policy": args.tail_policy} if args.tail_policy else {}),
                **({"full_tail": True} if args.full_tail else {}),
                **({"tail_callbacks": tail_callbacks} if args.share_tail else {}),
                **({"pair_policy": args.pair_policy, "pair_callbacks": pair_callbacks}
                   if getattr(args, "pair_policy", "") else {}),
                **({"last_wait_us": args.last_wait_us} if getattr(args, "last_wait_us", 0) else {}),
                "status": status,
                "trace_ok": True,
                "terminal": terminal._asdict(),
                "peer_stop": peer_stop,
                "rejected_after_stop": rejected,
                "forced_late_dispatch": args.late_dispatch,
                "stop_page": args.stop_page,
                "gap": capture.trace.read_window.gap
                if capture.trace.read_window
                else None,
            }
        )
    )
    print(
        out.name,
        status,
        round((clocks["end"] - clocks["read"]) / 1e6, 2),
        c.received,
        c.sent,
        "late",
        len(rejected),
        flush=True,
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--pace", type=Path, required=True)
    parser.add_argument("--relay", type=Path, required=True)
    parser.add_argument("--peer", type=Path)
    parser.add_argument(
        "--rates",
        nargs="+",
        type=int,
        choices=[115200, 1000000, 2000000],
        default=[1000000, 2000000],
    )
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument(
        "--cases",
        nargs="+",
        choices=["idle", "read", "up25", "down25", "up65", "down65", "up95", "down95"],
    )
    mode.add_argument(
        "--isolate",
        nargs="+",
        choices=[
            "baseline",
            "ackwrite",
            "peerread",
            "up",
            "down",
            "link",
            "router",
            "handler",
            "postmain",
            "prewrite",
            "preread",
            "inference",
            *m2_cpu_load.CASES,
        ],
        help="pulse one layer during the 64-tick window",
    )
    parser.add_argument(
        "--short-state", action="store_true", help="paired offline dqs endpoints, 255 B"
    )
    parser.add_argument(
        "--pick-order",
        choices=("original", "early"),
        help="trace router and compare one extra DISARM dispatch before simulated selection",
    )
    parser.add_argument(
        "--socket-trace",
        action="store_true",
        help="time local socket writes in short isolated runs",
    )
    parser.add_argument(
        "--queue-trace",
        action="store_true",
        help="record Bridge submission and callback entry in --isolate",
    )
    parser.add_argument(
        "--incident",
        action="store_true",
        help="read the guarded M2I1 incident ring in --isolate",
    )
    parser.add_argument("--trigger", type=int, default=3032)
    parser.add_argument(
        "--sustain",
        type=int,
        help="continuous clock, seconds from tick 3000 including a real startup",
    )
    parser.add_argument(
        "--sensor-replay",
        action="store_true",
        help="use 64 archived IMU and joint observations in the shadow window",
    )
    parser.add_argument(
        "--shadow-load",
        action="store_true",
        help="run the rt02 shadow loop with eight local ONNX models",
    )
    parser.add_argument("--hold-ms", type=int, default=65)
    parser.add_argument("--at", type=int, choices=[450, 1050])
    parser.add_argument("--ms", type=int, default=2400)
    injection = parser.add_mutually_exclusive_group()
    injection.add_argument(
        "--stop-inference",
        action="store_true",
        help="request stop while the shadow policy holds the policy lock",
    )
    injection.add_argument(
        "--late-dispatch",
        action="store_true",
        help="pause an awakened worker until after stop returns",
    )
    injection.add_argument(
        "--stop-page",
        type=int,
        choices=range(1, 65),
        help="issue stop between sending this page and reading its reply",
    )
    parser.add_argument(
        "--packed-trace",
        action="store_true",
        help="use bounded storage during sustained capture, export the same fields at stop",
    )
    parser.add_argument(
        "--pool-diagnostic",
        action="store_true",
        help="use the short local M2W4 diagnostic path, never export paired evidence",
    )
    parser.add_argument(
        "--gap-trace",
        action="store_true",
        help="keep native timing windows on late or missing primary submissions",
    )
    parser.add_argument(
        "--ingress",
        action="store_true",
        help="trace the local MCU queue, poll, socket writes and pacer input",
    )
    parser.add_argument(
        "--flush-main",
        action="store_true",
        help="local candidate only, poll and flush after primary success",
    )
    parser.add_argument(
        "--retry-trace",
        action="store_true",
        help="record evaluated retry gates in mcu.csv.retry",
    )
    parser.add_argument(
        "--ack-trace",
        action="store_true",
        help="short --retry-trace run with instrumented relay and pacer",
    )
    parser.add_argument(
        "--segment-trace",
        action="store_true",
        help="M2G2 with --ack-trace instead of --retry-trace",
    )
    warmup = parser.add_mutually_exclusive_group()
    warmup.add_argument("--segment-warmup", action="store_true")
    warmup.add_argument(
        "--segment-refresh",
        action="store_true",
        help="Include a periodic route refresh in the capture window",
    )
    parser.add_argument(
        "--router-pair",
        action="store_true",
        help="Run the socketpair-only main.go fixture with two local stats reads",
    )
    parser.add_argument(
        "--router-timing",
        action="store_true",
        help="Read the bounded ACK trace from a timing-enabled private main.go fixture",
    )
    parser.add_argument(
        "--router-history",
        action="store_true",
        help="Cross-check sparse and recent acknowledgement records",
    )
    parser.add_argument(
        "--observer-process",
        choices=("complete", "partial"),
        help="Use an isolated local stats reader and optionally exit mid-reply",
    )
    parser.add_argument(
        "--router-observer",
        action="store_true",
        help="Read sparse history on a second local Bridge, close it and check the application",
    )
    parser.add_argument(
        "--echo-gate",
        action="store_true",
        help="synthetic periodic DISARM only: require previous take echo",
    )
    parser.add_argument("--spacing", choices=("decision", "return"),
                        help="offline periodic DISARM decision or additional return gate")
    parser.add_argument("--prewrite", choices=("observe", "recheck"),
                        help="one local periodic decision, with actual socket trace")
    parser.add_argument("--notify-delay-ms", type=int, choices=(0, 24, 36, 65, 80), default=0)
    parser.add_argument(
        "--diagnostic-slot",
        type=int,
        choices=(150, 151, 152, 154),
        help="Private fixture only: 154 waits for pair and checks write space",
    )
    parser.add_argument("--dispatch-lead", type=int, choices=(0, 1, 12), default=0,
                        help="Extra simulated dispatch ticks before 2999 in baseline decode trials")
    parser.add_argument("--decode-trace", action="store_true")
    parser.add_argument("--tail-cycle", action="store_true",
                        help="Rotate three diagnostic policies over the same private peer")
    parser.add_argument("--share-tail", action="store_true")
    parser.add_argument("--full-tail", action="store_true")
    parser.add_argument("--pair-cycle", action="store_true",
                        help="alternate original and three-slot pair streams in the private simulator")
    parser.add_argument("--retry-cycle", action="store_true",
                        help="compare two final DISARM retry waits with original packet boundaries")
    parser.add_argument("--pause-report", type=int, choices=(149, 150, 153, 154), default=150)
    args = parser.parse_args()
    if args.retry_cycle:
        if args.pair_cycle or args.pause_report != 153 or args.isolate != ["down"]:
            parser.error("retry cycle requires the isolated report 153 downlink fixture")
        args.pair_cycle = True
    if args.dispatch_lead and (not args.decode_trace or args.isolate != ["baseline"] or not args.segment_warmup):
        parser.error("dispatch lead requires warmup and baseline-only decode tracing")
    if args.pair_cycle and (args.tail_cycle or args.pause_report not in (153,154)
                            or args.diagnostic_slot != 150 or not args.decode_trace):
        parser.error("pair cycle requires original diagnostic order, decode tracing and report 153 or 154")
    if args.decode_trace and not (args.tail_cycle or args.pair_cycle):
        parser.error("decode tracing requires an isolated tail cycle")
    args.tail_policy = None
    if args.tail_cycle or args.pair_cycle:
        if args.full_tail or args.share_tail or not args.isolate:
            parser.error("tail cycle sets both sharing flags and requires isolated trials")
        args.share_tail = True
    if args.full_tail and not args.share_tail:
        parser.error("--full-tail requires --share-tail")
    if args.share_tail and (args.diagnostic_slot != 150 or args.shadow_load):
        parser.error("tail sharing requires original diagnostic timing in the private fixture")
    if args.pause_report != 150 and args.diagnostic_slot not in (150, 154):
        parser.error("pair timing comparison requires original or pair-aware schedule")
    if args.diagnostic_slot and (
        not args.router_history
        or args.peer
        or args.trigger not in (3032, 3033)
        or args.short_state
        or args.sustain
        or args.observer_process
    ):
        parser.error("diagnostic slot requires original packet history fixture at 3032 or 3033")
    if args.prewrite and (not args.router_pair or not args.socket_trace or args.spacing
                          or args.echo_gate or args.late_dispatch or args.peer or args.queue_trace or args.shadow_load):
        parser.error("prewrite requires isolated Router pair and socket trace")
    if not args.prewrite and args.notify_delay_ms > 36:
        parser.error("extended delay requires prewrite")
    if args.notify_delay_ms and not (args.spacing or args.prewrite):
        parser.error("notify delay requires spacing or prewrite trial")
    if args.spacing and (not args.router_pair or args.echo_gate or args.peer
                         or args.shadow_load or args.sustain or args.late_dispatch):
        parser.error("spacing requires fresh isolated Router pair trials")
    if args.echo_gate and (
        not args.router_pair or args.peer or args.shadow_load or args.sustain
    ):
        parser.error("echo comparison requires fresh simulated Router pair trials")
    if args.observer_process and not args.router_observer:
        parser.error("observer process needs --router-observer")
    if args.router_observer and not args.router_history:
        parser.error("observer needs --router-history")
    if args.router_history and not args.router_timing:
        parser.error("router history requires --router-timing")
    if args.router_timing and not args.router_pair:
        parser.error("router timing requires --router-pair")
    if args.router_pair and (
        not args.segment_warmup
        or args.incident
        or args.pick_order
        or args.queue_trace
        or args.shadow_load
        or args.stop_page
        or not args.isolate
        or set(args.isolate)
        - {"baseline", "up", "down", "peerread", "link", "ackwrite"}
        or ("ackwrite" in args.isolate and not args.router_timing)
    ):
        parser.error("router pair needs warm segment trials without relay pulses")
    if (args.segment_warmup or args.segment_refresh) and (
        not args.segment_trace or args.ms < 2600
    ):
        parser.error("segment pre-roll requires --segment-trace and at least 2600 ms")
    if args.segment_trace and (
        not args.ack_trace
        or args.retry_trace
        or args.pool_diagnostic
        or args.peer
        or not args.isolate
    ):
        parser.error(
            "--segment-trace requires fresh --isolate --ack-trace without --pool-diagnostic or --retry-trace"
        )
    if args.pick_order and (
        not args.socket_trace
        or not args.segment_trace
        or args.short_state
        or args.peer
        or args.shadow_load
    ):
        parser.error(
            "pick order requires fresh short full DISARM socket and segment trace"
        )
    if args.socket_trace and (
        not args.isolate or not (args.queue_trace or args.prewrite) or args.sustain or args.ms > 3000
    ):
        parser.error("socket trace requires short isolated queue or prewrite trace")
    if {"ackwrite", "peerread"}.intersection(args.isolate or []) and not args.ack_trace:
        parser.error("ACK pulses require --ack-trace")
    if args.ack_trace and (
        not (args.retry_trace or args.segment_trace) or args.sustain or args.ms > 3000
    ):
        parser.error(
            "--ack-trace requires short --retry-trace or --segment-trace up to 3000 ms"
        )
    if args.retry_trace and (args.peer or not args.isolate):
        parser.error("--retry-trace requires --isolate and a fresh peer build")
    if (
        args.flush_main
        or {"postmain", "prewrite", "preread"}.intersection(args.isolate or [])
    ) and not args.ingress:
        parser.error("handoff probes require --ingress")
    if args.ingress and not (
        args.isolate
        and args.queue_trace
        and args.incident
        and args.shadow_load
        and not args.short_state
        and not args.sustain
        and not args.pool_diagnostic
        and not args.sensor_replay
    ):
        parser.error(
            "--ingress requires short full-state --isolate with --queue-trace --incident --shadow-load"
        )
    if args.pool_diagnostic and not (
        args.incident
        and args.isolate
        and args.queue_trace
        and args.sustain is None
        and not args.peer
        and not args.short_state
    ):
        parser.error(
            "M2W4 requires a fresh short --isolate --incident --queue-trace run with full state"
        )
    if args.packed_trace and not args.sustain:
        parser.error("--packed-trace requires --sustain")
    if args.gap_trace and not (args.ingress or args.sustain):
        parser.error("--gap-trace needs --sustain or a short --ingress reference")
    if args.sustain is not None and not (
        1 <= args.sustain <= 1800
        and args.isolate == ["baseline"]
        and args.shadow_load
        and args.incident
        and args.queue_trace
        and not args.sensor_replay
        and not args.short_state
    ):
        parser.error(
            "controlled duration requires 1..1800, --isolate baseline --shadow-load --incident --queue-trace and full synthetic state"
        )
    if args.sensor_replay and not (args.isolate and args.shadow_load):
        parser.error("sensor replay requires --isolate and --shadow-load")
    if args.isolate:
        if (
            args.stop_page
            or args.late_dispatch
            or args.stop_inference
            or args.at is not None
        ):
            parser.error("one injection at a time")
        if not (3004 <= args.trigger <= 3042 and 1 <= args.hold_ms <= 150):
            parser.error("trigger 3004..3042 and hold-ms 1..150 required")
        args.cases = args.isolate
    else:
        if (
            args.queue_trace
            or args.incident
            or args.short_state
            or args.trigger != 3032
            or args.hold_ms != 65
        ):
            parser.error("probe options require --isolate")
        args.cases = args.cases or ["idle", "read", "up25", "down25"]
        args.at = args.at or 1050
    if args.stop_page and "idle" in args.cases:
        parser.error("--stop-page requires a read case")
    if (
        {"inference", *m2_cpu_load.CASES}.intersection(args.cases)
        or args.stop_inference
    ) and not args.shadow_load:
        parser.error("inference or CPU pulse needs --shadow-load")
    assert 1500 <= args.ms <= 19000
    base = args.output.resolve()
    base.mkdir()
    if not args.peer:
        build(
            base,
            incident=args.incident,
            pooled=args.pool_diagnostic,
            retry_trace=args.retry_trace,
            ack_trace=args.ack_trace,
            segment_trace=args.segment_trace,
            share_tail=args.share_tail,
            decode_trace=args.decode_trace,
        )
        args.peer = base / "peer"
    Bridge, env = libraries()
    with contextlib.ExitStack() as stack:
        lib = shadow.runtime(stack, ARCHIVE) if args.shadow_load else None
        if lib:
            env = dict(vars(lib.controller))
        if args.retry_cycle:
            for offset, delays in enumerate(((1000, 400), (400, 1000)), 1):
                for rate in args.rates:
                    for delay in delays:
                        folder = base / f"{offset}-{delay}"
                        folder.mkdir(exist_ok=True)
                        trial = NS(**(vars(args) | {
                            "tail_policy": "separate", "pair_policy": "original", "last_wait_us": delay
                        }))
                        run(folder, trial, Bridge, env, rate, "down", lib)
        elif args.pair_cycle:
            for offset, policies in enumerate((("original","split"), ("split","original")), 1):
                for case in args.cases:
                    for rate in args.rates:
                        for policy in policies:
                            folder = base / f"{offset}-{policy}"
                            folder.mkdir(exist_ok=True)
                            trial = NS(**(vars(args) | {
                                "tail_policy": "separate", "pair_policy": policy
                            }))
                            run(folder, trial, Bridge, env, rate, case, lib)
        elif args.tail_cycle:
            policies = ("separate", "pressure", "always")
            for offset in range(len(policies)):
                for case in args.cases:
                    for rate in args.rates:
                        for policy in policies[offset:] + policies[:offset]:
                            folder = base / f"{offset + 1}-{policy}"
                            folder.mkdir(exist_ok=True)
                            trial = NS(**(vars(args) | {
                                "tail_policy": policy, "full_tail": policy != "separate"
                            }))
                            run(folder, trial, Bridge, env, rate, case, lib)
        else:
            for rate in args.rates:
                for case in args.cases:
                    run(base, args, Bridge, env, rate, case, lib)


if __name__ == "__main__":
    main()
