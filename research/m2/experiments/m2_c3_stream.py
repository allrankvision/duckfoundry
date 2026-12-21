"""Pinned C3 host with Bridge 0.5.0 on an anonymous local socket pair only."""

import argparse
import json
import select
import socket
import struct
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import m2_slot_concurrent as slot
from m2_luwu_concurrent import NS, check, clock, frame, rows
from m2_luwu_host import replace_once
from m2_read_span import History, Spans, admissible

# Each fault starts on an even source, and the subsequent twelve samples are
# absent by construction. Do not count these omissions as Bridge losses.
FAULTS = {51: "split", 91: "queue", 131: "reader"}
COUNT = 180
VARIANTS = ("full", "lite", "first", "history")


def candidate(files):
    """Stage two exact edits in a throwaway, hash-checked copy only."""
    result = files.copy()
    for name, old, new in [
        (
            "controller.py",
            "            mark.outcome = PUBLISHED",
            "            self._m2_origin = self._m2_input.bind(fb)\n            mark.outcome = PUBLISHED",
        ),
        (
            "m2_stop_fence.py",
            "received = round(controller.rx_time * 1e9)",
            "received = min(round(controller.rx_time * 1e9), controller._m2_input.stamp(controller, link))",
        ),
    ]:
        check(
            slot.builds.build.sha(files[name]) == slot.reference()["lite"][name],
            "candidate source",
        )
        result[name] = replace_once(files[name].decode(), old, new).encode()
    return result


class Ingress:
    def __init__(self, mode, controller, timer):
        self.mode = mode
        self.pending = threading.local()
        self.history = History()
        self.timeline = []
        self.complete = threading.Event()
        self.pause = threading.Event()
        self.unblock = threading.Event()
        self.reading = threading.Event()
        self.spans = Spans()
        self.c = controller
        self.generation = controller.generation
        self.timer = timer
        if mode in ("first", "history"):
            controller._m2_input = self
            ready = timer.ready

            def checked(now):
                fb = ready(now)
                if fb is not None and admissible(
                    now, self.stamp(controller, self.link)
                ):
                    return fb
                return None

            timer.ready = checked

    def bind(self, fb):
        seq, sample, stamp = self.pending.value
        check((fb.seq, fb.sample_us) == (seq, sample), "wrong publication")
        return fb, self.link, stamp

    def stamp(self, c, link):
        fb, origin, stamp = c._m2_origin
        check(
            c is self.c
            and fb is c.feedback
            and origin is link
            and c.generation == self.generation
            and self.conn._transport is link
            and self.conn._is_connected_flag.is_set(),
            "retired feedback",
        )
        return stamp

    def decoder(self, codec, **kw):
        unpacker = codec.Unpacker(**kw)

        def messages():
            for msg in unpacker:
                self.current = self.spans.consume(unpacker.tell())
                yield msg

        return type(
            "Tracked",
            (),
            {"feed": staticmethod(unpacker.feed), "__iter__": lambda _: messages()},
        )()

    def incoming(self, raw):
        before = clock()
        seq, sample = struct.unpack_from("<II", raw, 8)
        first, last = self.current
        projected = self.history.observe(sample, first)
        line = [seq, sample, first, last, before, projected, threading.get_native_id()]
        self.timeline.append(line)
        return line

    def install(self, conn, link):
        self.conn, self.link = conn, link
        receive = link.recv

        def read(n):
            if self.pause.is_set():
                self.reading.set()
                check(self.unblock.wait(2), "reader stalled")
            data = receive(n)
            if data:
                self.spans.append(len(data), clock())
            return data

        link.recv = read
        d = conn._dispatcher
        submit = d.submit

        def enqueue(fn, name, mid, args):
            if name != "duck_state":
                return submit(fn, name, mid, args)
            line = self.incoming(args[0])

            def handle(raw):
                line.extend((clock(), threading.get_native_id()))
                self.pending.value = (
                    line[0],
                    line[1],
                    line[5] if self.mode == "history" else line[2],
                )
                try:
                    fn(raw)
                    line.append(clock())
                    if line[0] == self.final:
                        self.complete.set()
                finally:
                    del self.pending.value

            return submit(handle, name, mid, args)

        d.submit = enqueue


class Mailbox:
    """Single simulated peer. Serialize command publication and feedback picks."""

    def __init__(self):
        self.lock = threading.Lock()
        self.arrivals = []
        self.takes = []
        self.polls = []
        self.drained = False

    def publish(self, number, sample):
        with self.lock:
            self.arrivals.append([number, sample, clock()])

    def take(self, seq):
        with self.lock:
            at = clock()
            number, _, seen = self.arrivals[-1] if self.arrivals else (0, 0, at)
            self.takes.append([seq, at, number])
            return number, (at - seen) // 1000 if number else 0xFFFFFFFF

    def read(self, drain):
        while drain():
            pass
        self.drained = True

    def watch(self, lease):
        tick = lease.tick

        def poll(**kwargs):
            before = clock()
            tick(**kwargs)
            self.polls.append([before, clock()])

        lease.tick = poll


def exercise(root, mode, inject, *, mailbox=None):
    sys.path.insert(0, str(root))
    import controller
    import m2_host_timing
    import m2_stop_fence
    import motion_access
    import posture_controller
    import wire

    for module in (
        controller,
        posture_controller,
        motion_access,
        wire,
        m2_host_timing,
        m2_stop_fence,
    ):
        check(Path(module.__file__).parent == root, f"module shadow {module.__name__}")
    from verify_m2_bridge_delivery import load

    Bridge, codec = load()
    from router_bridge import connection
    from router_bridge.transport import Transport

    sys.setswitchinterval(0.001)
    source = rows(COUNT)
    targets = FAULTS if inject else {}
    skip = {i + j for i in targets for j in range(1, 13)}
    data = []
    sent = []
    tasks = []
    bridge = Bridge("unix:///unused-local-replay")
    conn = bridge._connection
    c = posture_controller.PostureController(bridge, data_dir=str(root.parent))
    timer = slot.timer_class((root / slot.COCKPIT).read_bytes())(c)
    c._m2_trace = trace = m2_host_timing.Trace(c.lock, 4 * COUNT, owner=c)
    lease = motion_access.MotionAccess(c)
    if mailbox is not None:
        mailbox.watch(lease)
    policy = threading.Thread(target=c.run, name="policy50", daemon=True)
    check(c.mode == "shadow" and lease.lock is c.lock, "shadow")
    ingress = Ingress(mode, c, timer)
    ingress.final = source[-1]["seq"]
    local, peer = socket.socketpair()
    link = Transport(local)
    ingress.install(conn, link)
    wrapped = SimpleNamespace(
        Unpacker=lambda **kw: ingress.decoder(codec, **kw), exceptions=codec.exceptions
    )
    gate = threading.Event()
    blocked = threading.Event()

    def hold():
        blocked.set()
        check(gate.wait(2), "queue stalled")

    def pack(method, *args):
        return codec.packb([2, method, list(args)], use_bin_type=True)

    with (
        local,
        peer,
        patch.object(Transport, "connect", side_effect=[link]),
        patch.object(connection, "msgpack", wrapped),
    ):
        decoder = codec.Unpacker(raw=False)

        def drain():
            chunk = peer.recv(8192)
            if not chunk:
                return False
            decoder.feed(chunk)
            for message in decoder:
                check(
                    len(message) == 3
                    and message[:2] == [2, "duck_command"]
                    and len(message[2]) == 1,
                    "wrong method",
                )
                payload = message[2][0]
                _, number, sample, *_ = wire.COMMAND.unpack(payload)
                check(
                    number == len(sent) + 1
                    and payload == wire.encode_command(number, sample, 0, [0.0] * 15),
                    "not DISARM",
                )
                sent.append([number, sample])
                if mailbox is not None:
                    mailbox.publish(number, sample)
            return True

        receiver = None
        try:
            peer.settimeout(2)
            check(bridge.connect(timeout=2), "no socket pair")
            c._m2_fence.bind_terminal(bridge)
            conn._dispatcher.add("duck_state", c.receive)
            conn._dispatcher.add("hold", hold)
            conn._dispatcher.add("marker", lambda: None)
            if mailbox is not None:
                receiver = threading.Thread(
                    target=mailbox.read, args=(drain,), name="local-peer"
                )
                receiver.start()
            start = clock() + 5_000_000

            def until(deadline):
                left = deadline - clock()
                if left > 0:
                    time.sleep(left / 1e9)

            def delay(index):
                # Keep taking commands on the peer while only the feedback
                # path is paused. Withhold 12 input frames as in the original.
                release = clock() + 95_000_000
                if mailbox is not None:
                    for n in range(index + 1, index + 10):
                        until(start + n * NS)
                        mailbox.take(source[n]["seq"])
                until(release)

            for i, row in enumerate(source):
                due = start + i * NS
                if i in skip:
                    if mailbox is not None and row["seq"] > mailbox.takes[-1][0]:
                        until(due)
                        mailbox.take(row["seq"])
                    continue
                until(due)
                case = targets.get(i)
                if case == "queue":
                    peer.sendall(pack("hold"))
                    check(blocked.wait(1), "no queue hold")
                if case == "reader":
                    ingress.pause.set()
                    peer.sendall(pack("marker"))
                    check(ingress.reading.wait(1), "no reader hold")
                if mailbox is None:
                    while select.select([peer], [], [], 0)[0]:
                        check(drain(), "disconnected")
                        seen = clock()
                    echo = sent[-1][0] if sent else 0
                    age = (clock() - seen) // 1000 if sent else 0xFFFFFFFF
                else:
                    echo, age = mailbox.take(row["seq"])
                raw = bytearray(frame(wire, row, echo, age))
                raw[5] = 0xE1
                packet = pack(
                    "duck_state", bytes(raw) + wire.KNEE_LOAD.pack(0xF000, 0, 0)
                )
                data.append([row["seq"], due, clock(), case])
                if case == "split":
                    peer.sendall(packet[:43])
                    delay(i)
                    peer.sendall(packet[43:])
                else:
                    peer.sendall(packet)
                    if case:
                        delay(i)
                        if case == "queue":
                            gate.set()
                        elif case == "reader":
                            ingress.pause.clear()
                            ingress.unblock.set()
                if i == 5:
                    timer.start()
                    policy.start()
                    lease.start()
                    tasks = [timer.thread, policy, lease.thread, lease.speech_thread]
            check(
                ingress.complete.wait(1) and all(t.is_alive() for t in tasks),
                f"lost input {ingress.complete.is_set()} {[t.name for t in tasks if not t.is_alive()]} {timer.error} {c.last_error} {c.sent} {c.received}",
            )
            time.sleep(0.021)
        finally:
            gate.set()
            ingress.unblock.set()
            c.stop_event.set()
            lease.stop_event.set()
            timer.event.set()
            for t in tasks:
                t.join(1)
                check(not t.is_alive(), "shutdown")
            bridge.disconnect()
            if receiver is not None:
                receiver.join(3)
                check(
                    not receiver.is_alive() and mailbox.drained,
                    "peer did not finish",
                )
        if mailbox is None:
            while drain():
                pass
    check(
        not timer.error
        and not c.last_error
        and not c.bad_frames
        and c.mode == "shadow"
        and c.inferred > 0
        and c.sent == timer.sends == len(sent) > 0
        and c.received == len(data)
        and c.gaps == len(skip),
        f"unexpected counters {timer.error} {c.last_error} {c.bad_frames} {c.mode} {c.inferred} {c.sent} {timer.sends} {len(sent)} {c.received} {c.gaps}",
    )
    check(ingress.spans.end == ingress.spans.consumed, "incomplete stream")
    record = {
        "mode": mode,
        "inject": inject,
        "roles": {t.name: t.native_id for t in tasks},
        "inputs": data,
        "rx": ingress.timeline,
        "sent": sent,
        "skipped": timer.skipped,
        "inferred": c.inferred,
        "hardware_clearance": False,
    }
    if mailbox is not None:
        record.update(
            arrivals=mailbox.arrivals, takes=mailbox.takes, polls=mailbox.polls
        )
    return record, trace.seal()


def worker(root, output, mode, inject, measure):
    # A clean interpreter must resolve all staged modules from this tree.
    check(not any(f.stem in sys.modules for f in root.glob("*.py")), "preloaded host")
    record, raw = exercise(root, mode, inject, mailbox=Mailbox() if measure else None)
    (output / "record.json").write_text(json.dumps(record))
    (output / "trace.bin").write_bytes(raw)


def run(path, mode, inject, *, measure=False, storage=None):
    files = slot.host_pair()["full" if mode == "full" else "lite"]
    if mode in ("first", "history"):
        files = candidate(files)
    pins = slot.builds.build.inventory(files)
    # Building a historical host imports the current tooling. Never let the
    # staged runtime share modules or class identities with that builder.
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp) / "host"
        root.mkdir()
        for name, raw in files.items():
            (root / name).write_bytes(raw)
        slot.builds.build.verify(root, pins)
        code = (
            "import sys; from pathlib import Path; sys.path.insert(0,sys.argv[1]); "
            "from m2_c3_stream import worker; "
            "worker(Path(sys.argv[2]),Path(sys.argv[3]),sys.argv[4],"
            "sys.argv[5]=='1',sys.argv[6]=='1')"
        )
        if storage is not None:
            storage, separator, probe = storage.partition("+")
            modules = {
                "": "m2_ring_load",
                "queue": "m2_queue_probe",
                "clock": "m2_queue_clock",
                "export": "m2_live_export",
                "bounded": "m2_export_fault",
            }
            check(
                probe in modules
                and bool(separator) == bool(probe)
                and (
                    (storage in ("plain", "packed") and probe in ("", "queue", "clock"))
                    or (
                        probe == "bounded"
                        and storage
                        in ("normal", "idle", "blocked", "slow", "eof", "cancel")
                    )
                    or (
                        probe == "export"
                        and storage
                        in (
                            "idle",
                            "bulk",
                            "sliced",
                            "process",
                            "original",
                            "original_idle",
                        )
                    )
                    or (storage == "calibrate" and probe == "clock")
                )
                and measure
                and mode == "lite"
                and not inject,
                "storage trial",
            )
            worker_module = modules[probe]
            code = (
                "import sys; from pathlib import Path; sys.path.insert(0,sys.argv[1]); "
                f"from {worker_module} import worker; "
                "worker(Path(sys.argv[2]),Path(sys.argv[3]),sys.argv[7])"
            )
        subprocess.run(
            [
                sys.executable,
                "-I",
                "-B",
                "-c",
                code,
                str(Path(__file__).resolve().parent),
                root,
                tmp,
                mode,
                str(int(inject)),
                str(int(measure)),
                storage or "",
            ],
            check=True,
            timeout=60 if storage else 30,
        )
        slot.builds.build.verify(root, pins)
        record = json.loads((Path(tmp) / "record.json").read_bytes())
        raw = (Path(tmp) / "trace.bin").read_bytes()
    record["pins"] = pins
    path.mkdir()
    (path / "run.json").write_text(json.dumps(record))
    (path / "trace.bin").write_bytes(raw)


if __name__ == "__main__":
    cli = argparse.ArgumentParser()
    cli.add_argument("folder", type=Path)
    cli.add_argument("mode", choices=VARIANTS)
    cli.add_argument("--inject", action="store_true")
    cli.add_argument("--measure", action="store_true")
    args = cli.parse_args()
    run(args.folder, args.mode, args.inject, measure=args.measure)
