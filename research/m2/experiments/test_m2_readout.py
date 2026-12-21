"""Synthetic Unix streams only. No Router, driver or physical endpoints."""

import socket
import sys
import tempfile
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

try:
    import msgpack
except ImportError:
    from pip._vendor import msgpack

import m2_capture_reader as binding
import m2_readout as readout
from test_m2_pages import Server
from test_m2_capture import EARLY_FEEDBACK


def tail_blocks(legacy=False):
    import m2_incident_reader as ring
    import m2_voltage_reader as voltage

    # Short synthetic tail. The last state consumes a fresh command.
    incident = [ring.MAGIC, 40, 18, 40, 0, 0, 5003, 5003]
    for seq in range(4964, 5004):
        t = (seq - 3000) * 10000
        incident.extend([seq, t, t + 1, t + 2, t + 3, t + 4, t + 5])
        incident.extend(
            [1, 23, t - 9996, t - 200, 0, 0, 0, 6, 0, 0, 0]
            if seq == 5003
            else [0] * 7 + [4, 0, 0, 0]
        )
    block = (
        [voltage.MAGIC, 85, 3000, 2004, 0, 0, 0]
        + [2004, 3000, 3000, 0x5151] * 15
        + [0] * 18
    )
    row = [3000, 70, 80, 85, 110, 150, 10070, 0, 0]
    timing = [0x4D325431, 80, 3000, 2004, 0, 0, 0, 9] + row * 5 + [0] * 27
    pages = [(4066, 40), (4106, 40)]
    if not legacy:
        row.extend([145, 151])
        timing = (
            [0x4D324B31, 120, 3000, 2004, 0, 0, 0, 11, 0, 0]
            + row * 5
            + [0] * 33
            + row * 2
        )
        pages.append((4146, 40))
    return incident, block, timing, pages


def append_refusal(board, startup, lost):
    import struct

    b = board.bound
    w = board.counters
    first = 5000 if lost else 0
    b.extend(
        [
            0x4D325231,
            first,
            5001 if lost else 0,
            5002 if lost else 5003,
            5003,
            8,
            *struct.unpack("<4I", startup),
        ]
    )
    if not lost:
        b.extend([0] * 30)
        return
    t = 20000000
    b.extend(
        [t + 2, t + 2, t + 3, t + 3, t + 3, t + 4, t - 100, t + 4, t + 4, t + 5]
    )
    b.extend(b[5266 - 3239 + 10 : 5266 - 3239 + 30])
    # M2I1 observes the refusal on the next tick.
    ring = 3253 - 3239
    b[ring + 4 : ring + 6] = [5002, 1]
    for i in (38, 39):
        b[ring + 8 + i * 18 + 17] = 5001
    # One final capacity failure, no retry because of a newer report.
    begin = t + 10100
    gate = 4202 - 3239
    b[gate + 3] += 1
    b[gate + 41 : gate + 52] = [
        5001,
        0x30100,
        begin,
        1800,
        140,
        0,
        769,
        7,
        8,
        25,
        25,
    ]
    b[9] += 1
    w.update(enumerate([4, 3, 4], 277 + 3))
    w.update(
        enumerate(
            [
                5001,
                0x30100,
                0,
                begin,
                begin + 128,
                0,
                begin + 64,
                128 << 16,
                (4 << 16) | 256,
                0x03040404,
                48,
                903,
                21,
                902,
                2,
                874,
                0,
                31,
            ],
            277 + 8 + 3 * 18,
        )
    )
    w.update(enumerate([2, 1, 2, 1, 2, 2, 1], 135 + 11))
    event = [5001, 0x3030100, 0, (150 << 16) | 128]
    for off in (82, 126):
        w.update(enumerate(event, 135 + off))


class ReadoutTests(unittest.TestCase):
    def setUp(self):
        self.board = Server()
        self.c = self.board.c
        self.enterContext(patch.dict(sys.modules, {"msgpack": msgpack}))
        temp = self.enterContext(tempfile.TemporaryDirectory(dir="/tmp"))
        self.path = temp + "/local"
        listener = self.enterContext(socket.socket(socket.AF_UNIX))
        listener.bind(self.path)
        listener.listen(1)
        listener.settimeout(1)
        self.listener = listener
        self.pool = self.enterContext(ThreadPoolExecutor(max_workers=1))
        self.release = threading.Event()
        self.addCleanup(self.release.set)

    def prepare_pages(self, segment_links, with_stages):
        incident, block, timing, _ = tail_blocks()
        self.board.full = lambda: self.board.bound.extend(incident + block + timing)

        if segment_links is not None:
            import struct

            self.startup = bytes(range(16))

            def full():
                self.board.bound[10:12] = [1000000] * 2
                begin = 0xFFFFFF00
                gate = [
                    0x4D324732,
                    11,
                    96,
                    3,
                    *struct.unpack("<4I", self.startup),
                    3001,
                    0x30100,
                    begin,
                    0xFFFFFE00,
                    140,
                    200,
                    518,
                    7,
                    8,
                    24,
                    24,
                    3001,
                    0x10200,
                    begin,
                    0,
                    2100,
                    2120,
                    518,
                    0,
                    0,
                    0,
                    0,
                    3001,
                    0x300,
                    begin,
                    1800,
                    0,
                    0,
                    0,
                    7,
                    8,
                    24,
                    24,
                ]
                self.board.bound.extend(incident + block + timing + [0] * 16 + gate)
                if with_stages:
                    self.board.bound.extend([0] * (5266 - 3239 - len(self.board.bound)))
                    self.board.bound.extend(
                        [
                            0x4D324431,
                            5001,
                            1,
                            5002,
                            1,
                            3150,
                            *struct.unpack("<4I", self.startup),
                        ]
                    )
                    for seq in (5001, 5002, 5003):
                        t = (seq - 3000) * 10000
                        imu = t - 100 if seq != 5002 else t - 10100
                        self.board.bound.extend(
                            [
                                t + 2,
                                t + 2,
                                t + 3,
                                t + 3,
                                t + 3,
                                t + 4,
                                imu,
                                t + 4,
                                t + 4,
                                t + 5,
                            ]
                        )

            self.board.full = full

    def serve(self, fault):
        with self.listener.accept()[0] as peer:
            peer.settimeout(1)
            unpack = msgpack.Unpacker(raw=False)
            while data := peer.recv(256):
                unpack.feed(data)
                for kind, seq, method, (arg,) in unpack:
                    self.assertEqual(kind, 0)
                    value = self.board.call(method, arg, 0.2)
                    if seq == 1:
                        if getattr(self, "stamped", False):
                            self.assertEqual(value, binding.MAGIC)
                            value = readout.binding_bytes(
                                arg,
                                startup=getattr(self, "startup", None),
                                with_stages=getattr(self, "stages", False),
                            )
                        self.board.full()
                    packet = [1, seq, None, value]
                    if fault(peer, packet):
                        return
                    wire = msgpack.packb(packet, use_bin_type=True)
                    peer.sendall(wire[:5])
                    peer.sendall(wire[5:])

    def bind(self, **options):
        cap = binding.Capture(
            self.c,
            lambda: 0,
            lambda: self.board.boot,
            capacity=options.pop("capacity", 4),
            readout_path=Path(self.path),
            **options,
        )
        self.c.feedback.seq = 183350
        self.addCleanup(cap.close)
        return cap

    def test_complete_private_stream(self):
        self.c.bridge = object()
        original = self.c.bridge
        server = self.pool.submit(self.serve, lambda *_: False)
        with self.bind() as cap:
            result = cap.collect()
            self.assertFalse(result["capture"]["eligible_for_acceptance"])
            self.assertTrue(cap.rpc.closed)
            self.assertEqual(cap.rpc.stream.fileno(), -1)
            self.assertIs(self.c.bridge, original)
            self.assertEqual(len(self.board.packets), 163)
            with self.assertRaisesRegex(ValueError, "spent capture"):
                cap.collect()
        server.result(1)

    def test_stamped_capture_refuses_wrong_version_or_tag(self):
        self.stamped = True
        for fault in ("original", "wrong source", "wrong trial", "truncated", "zero"):
            with self.subTest(fault=fault):
                self.board = Server()
                self.c = self.board.c

                def corrupt(peer, packet, mode=fault):
                    value = packet[3]
                    self.assertEqual(len(value), 84)
                    packet[3] = {
                        "original": binding.MAGIC,
                        "wrong source": value[:20] + b"0" * 64,
                        "wrong trial": value[:4] + bytes(16) + value[20:],
                        "truncated": value[:-1],
                        "zero": bytes(84),
                    }[mode]

                server = self.pool.submit(self.serve, corrupt)
                with self.assertRaisesRegex(ValueError, "wrong MCU"):
                    self.bind(with_incident=True, with_voltage=True, with_timing=True)
                server.result(1)
                self.assertFalse(self.board.packets)

    def test_voltage_requires_paged_incident_before_binding(self):
        for opts in ({"with_incident": True}, {"readout_path": self.path}):
            with self.assertRaisesRegex(ValueError, "dedicated"):
                binding.Capture(
                    self.c,
                    lambda: 0,
                    lambda: self.board.boot,
                    with_voltage=True,
                    **opts,
                )
        self.assertIsNone(self.board.bound)

    def test_voltage_on_original_private_stream(self):
        import m2_voltage_reader as voltage
        from test_m2_incident import words

        incident = words()
        incident[4:6] = [0, 0]
        incident[7] = incident[6]
        for i in range(8 + 17, len(incident), 18):
            incident[i] = 0
        block = [voltage.MAGIC, 85, 3000, 2004, 0, 0, 0]
        block += [2004, 3000, 3000, 0x5151] * 15 + [0] * 18

        for fault in ("", "tag", "marker", "second", "late", "cross", "end"):
            with self.subTest(fault=fault):
                self.board = Server()
                self.c = self.board.c

                def inject(peer, packet, fault=fault):
                    if packet[1] == 1:
                        self.board.bound.extend(incident + block)
                    elif self.board.packets[-1][0] == voltage.OFFSET:
                        if fault == "marker":
                            self.board.bound[7] += 1
                        if fault == "tag":
                            data = bytearray(packet[3])
                            data[4] ^= 1
                            packet[3] = bytes(data)
                        if fault == "second":
                            self.board.bound[-85 + 10] = 0x5050
                        if fault == "late":
                            self.board.at = 15

                server = self.pool.submit(self.serve, inject)
                with self.bind(with_incident=True, with_voltage=True) as cap:
                    cap.clock = lambda: self.board.at
                    if fault in ("cross", "end"):
                        offset = voltage.OFFSET + (-1 if fault == "cross" else 84)
                        arg = readout.HEADER.pack(b"M2P1", cap.tag.bytes, 1, offset, 2)
                        with self.assertRaisesRegex(
                            ValueError, "invalid frozen request"
                        ):
                            cap.rpc.call("duck_m2_page", arg, timeout=0.2)
                        self.assertFalse(self.board.packets)
                    elif fault:
                        with self.assertRaises((TimeoutError, ValueError)):
                            cap.collect()
                        self.assertFalse(hasattr(cap, "_board"))
                        self.assertTrue(cap.trace.read_finished)
                    else:
                        result = cap.collect()
                        self.assertEqual(result["voltage"]["words"], block)
                        self.assertFalse(result["voltage"]["eligible_for_acceptance"])
                        self.assertEqual(len(self.board.packets), 207)
                        self.assertEqual(
                            self.board.packets[-8:],
                            [(3981, 40), (4021, 40), (4061, 5)] * 2
                            + [(3239, 14), (3239, 1)],
                        )
                    self.assertTrue(cap.rpc.closed)
                server.result(1)

    def test_voltage_export_replays_original_words(self):
        self.check_export(False)

    def test_timing_and_voltage_export(self):
        self.check_export(True)

    def test_legacy_timing_export(self):
        self.check_export(True, legacy=True)

    def check_export(self, timed, legacy=False):
        import json
        from types import SimpleNamespace

        import m2_host_timing as host

        self.stamped = timed
        incident, block, timing, pages = tail_blocks(legacy)
        self.board.full = lambda: self.board.bound.extend(incident + block + timing)
        server = self.pool.submit(self.serve, lambda *_: False)
        with self.bind(
            with_incident=True, with_voltage=True, with_timing=timed, capacity=6
        ) as cap:
            self.board.publish(cap)
            t = 1028000000
            self.board.at = self.c.rx_time = t / 1e9
            cap.clock = lambda: self.board.at
            cap.trace.ns = lambda: t
            for k in (host.RX, host.TX):
                with cap.trace.visit(self.c, k, t) as event:
                    event.frame = SimpleNamespace(
                        seq=5002, sample_us=20020004, enabled=False
                    )
                    event.point = event.begin = event.end = t
                    event.outcome = host.PUBLISHED if k == host.RX else host.SENT
                    if k == host.TX:
                        event.command = 23
                        event.gate = t
            data = cap.collect()
            if timed:
                self.assertEqual(
                    self.board.packets[-2 - 2 * len(pages) : -2], pages * 2
                )
                data["timing"]["words"].clear()
            data["voltage"]["words"][10] = 0x5050
            data["capture"]["words"].clear()
            path = Path(self.path).with_name("paired.bin")
            receipt = json.loads(json.dumps(cap.export(path)))
        server.result(1)
        raw = path.read_bytes()
        report = binding.review_voltage(receipt, raw)
        if timed:
            self.assertEqual(
                report["timing"]["rows"]["diagnostic_us"]["diagnostic_us"], 5
            )
        else:
            self.assertNotIn("timing", report)
        self.assertEqual(report["published_in_window"], 3)
        self.assertEqual(report["axes"][0]["low"], 81)
        self.assertFalse(report["hardware_clearance"])
        with self.assertRaises(ValueError):
            binding.review_voltage(receipt, raw[:-1])
        # A valid alternate trace with just a different last publication timestamp.
        other = bytearray(raw)
        for index in (4, 5):
            pos = host.HEAD.size + index * host.ROW.size
            fields = list(host.ROW.unpack_from(other, pos))
            fields[5] += 1
            host.ROW.pack_into(other, pos, *fields)
        with self.assertRaisesRegex(ValueError, "different host trace"):
            binding.review_voltage(receipt, bytes(other))
        for index in range(6):
            altered = json.loads(json.dumps(receipt))
            altered["voltage"]["blocks"][index].pop()
            with self.assertRaisesRegex(ValueError, "changed bundle"):
                binding.review_voltage(altered, raw)
        for field, value in (("tag", "0" * 32), ("join", {})):
            altered = dict(receipt)
            altered.pop("bundle_sha256")
            altered[field] = value
            altered["bundle_sha256"] = binding._digest(altered)
            with self.assertRaises(ValueError):
                binding.review_voltage(altered, raw)

    def test_fail_closed(self):
        for bad in (
            [True, 1, None, binding.MAGIC],
            [1, True, None, binding.MAGIC],
            [1, 2, None, binding.MAGIC],
            [1, 1, 1, binding.MAGIC],
            [1, 1, None, True],
            [1, 1, None, 0],
            [1, 1, None, bytes(193)],
        ):
            self.board = Server()
            self.c = self.board.c

            def respond(peer, packet, bad=bad):
                peer.sendall(msgpack.packb(bad, use_bin_type=True))
                return True

            server = self.pool.submit(self.serve, respond)
            with self.assertRaises(ValueError):
                self.bind()
            server.result(1)

    def test_truncated_page_no_retry(self):
        def respond(peer, packet):
            if packet[1] == 2:
                peer.sendall(msgpack.packb(packet)[:10])
                return True

        server = self.pool.submit(self.serve, respond)
        cap = self.bind()
        with self.assertRaises(ConnectionError):
            cap.collect()
        self.assertTrue(cap.rpc.closed)
        self.assertEqual(len(self.board.packets), 1)
        with self.assertRaisesRegex(ValueError, "missing paired read"):
            cap.export(None)
        server.result(1)

    def test_stop_during_reply(self):
        def respond(peer, packet):
            if packet[1] == 2:
                self.c.stop_event.set()
                self.assertTrue(self.release.wait(1))
                return True

        server = self.pool.submit(self.serve, respond)
        cap = self.bind()
        with self.assertRaisesRegex(RuntimeError, "controller stopped"):
            cap.collect()
        self.release.set()
        self.assertTrue(cap.rpc.closed)
        server.result(1)

    def test_stop_source_replaced(self):
        server = self.pool.submit(self.serve, lambda *_: False)
        cap = self.bind()
        self.c.stop_event = threading.Event()
        with self.assertRaisesRegex(ValueError, "controller replaced"):
            cap.collect()
        server.result(1)
        self.assertFalse(self.board.packets)

    def test_cancel_records_lock_end(self):
        server = self.pool.submit(self.serve, lambda *_: False)
        cap = self.bind()
        trace = {}
        self.c.stop_event.set()
        with self.assertRaisesRegex(RuntimeError, "controller stopped"):
            cap.collect(trace=trace)
        self.assertEqual(
            trace["checks"], [{"index": 3239, "lock_start": 0, "lock_end": 0}]
        )
        server.result(1)
        self.assertFalse(self.board.packets)

    def test_no_call_under_control_lock(self):
        with self.c.lock, self.assertRaisesRegex(RuntimeError, "under controller lock"):
            self.bind()

    def test_cancel_while_waiting_for_lock(self):
        started = threading.Event()

        def wait():
            started.set()
            return readout.acquire(self.c.lock, self.c.stop_event, 1)

        with self.c.lock:
            pending = self.pool.submit(wait)
            self.assertTrue(started.wait(1))
            self.c.stop_event.set()
            with self.assertRaisesRegex(RuntimeError, "controller stopped"):
                pending.result(0.5)

    def test_full_send_buffer_is_bounded(self):
        tx, rx = socket.socketpair()
        self.enterContext(rx)
        self.enterContext(tx)
        tx.setblocking(False)
        with self.assertRaises(BlockingIOError):
            while True:
                tx.send(bytes(4096))
        rpc = readout.Readout(self.path, self.c.stop_event, self.c.lock)
        rpc.stream, rpc.seq, rpc.tag = tx, 1, bytes(16)
        arg = readout.HEADER.pack(b"M2P1", rpc.tag, 1, 135, 1)
        with self.assertRaises(TimeoutError):
            rpc.call("duck_m2_page", arg, timeout=0.02)
        self.assertEqual(tx.fileno(), -1)
        self.assertTrue(rpc.closed)

    def test_never_send_control_or_rebind(self):
        rpc = readout.Readout(self.path, self.c.stop_event, self.c.lock)
        with self.assertRaises(ValueError):
            rpc.call("duck_command", bytes(16), timeout=0.2)
        self.assertIsNone(rpc.stream)
        with self.assertRaisesRegex(RuntimeError, "spent readout"):
            rpc.call("duck_m2_tag", bytes(16), timeout=0.2)


class StoppedCaptureTests(unittest.TestCase):
    setUp = ReadoutTests.setUp
    serve = ReadoutTests.serve

    @classmethod
    def setUpClass(cls):
        import json

        import m2_bundle_rehearsal as bundle
        import m2_restore_audit as audit

        cls.trial = (
            Path(__file__).resolve().parents[1]
            / "runs/m2-controller-20261219-p0-rt02/probe01"
        )
        if not cls.trial.exists():
            raise unittest.SkipTest("requires pinned rt02 host archive")
        raw = (cls.trial / "transaction.json").read_bytes()
        if audit.sha(raw) != audit.TRANSACTION:
            raise ValueError("wrong trial")
        tx = json.loads(raw)
        patch = audit.backup(
            (cls.trial / "bench-files.tar.gz").read_bytes(),
            {k: tx["after"][k] for k in tx["names"]},
        )
        cls.files = {"python/" + k: v for k, v in bundle.host_files(patch, tx).items()}

    def start_trial(self, fault="", *, segment_links=None, with_stages=False):
        self.stages = with_stages
        from types import SimpleNamespace as NS

        from m2_bundle_rehearsal import staged_fixture

        self.stamped = True
        f = self.fixture = staged_fixture(self.trial, self.files)
        self.c = self.board.c = c = f.c
        c.lock = f.lock = threading.RLock()
        c.generation = 2
        c.seq = 20
        c._imu_job = {"active": False}
        c.policy = NS(default_deg=())
        c._cancel_actions_locked = lambda: None
        notify = c.bridge.notify
        self.terminal = []

        def record(name, packet):
            if packet[1] != 0:
                return notify(name, packet)
            self.assertFalse(c.lock._is_owned())
            self.assertTrue(c.stop_event.is_set())
            self.assertEqual((name, packet[2]), ("duck_command", 0))
            self.terminal.append(packet[0])
            if fault == "notify":
                raise OSError("no return")

        c.bridge.notify = record
        f.receive(10, 0, 980000000, 0)
        self.assertEqual(f.dispatch(990000000), 0)
        self.assertFalse(f.sent)
        ReadoutTests.prepare_pages(self, segment_links, with_stages)

        def inject(peer, packet):
            if packet[1] == 2:
                if fault == "interrupt":
                    c.stop()
                if fault == "disconnect":
                    return True

        self.server = self.pool.submit(self.serve, inject)
        self.out = Path(self.path).with_name("trial.zip")
        cap = binding.Capture(
            c,
            f.time.monotonic,
            lambda: self.board.boot,
            capacity=16,
            readout_path=self.path,
            with_incident=True,
            with_voltage=True,
            with_timing=True,
            segment_links=segment_links,
            with_stages=with_stages,
        )
        self.addCleanup(cap.close)
        cap.trace.ns = f.time.monotonic_ns
        f.timer.thread = threading.current_thread()
        cap.attach_before_dispatch()
        with self.assertRaisesRegex(ValueError, "reused"):
            cap.attach_before_dispatch()
        self.assertEqual(f.dispatch(991000000), 0)
        self.assertFalse(f.sent)
        self.assertEqual(cap.trace.count, 0)
        del f.timer.thread
        for i, (seq, sample) in enumerate([*EARLY_FEEDBACK, (5002, 20020004)]):
            now = 1_000_000_000 + 20_000_000 * i
            f.receive(seq, sample, now, 100)
            f.dispatch(now + 1000)
        f.receive(183350, 1803500000, 1_060_000_000, 100)
        return cap

    def terminal_trial(self, flags=7, *, startup=None, command=24, with_stages=False):
        import struct

        cap = self.start_trial(segment_links=(7, 8), with_stages=with_stages)

        def terminal(ordinal, arg, reply):
            if self.board.packets[-1] != (4186, 16):
                return reply
            self.assertEqual(self.terminal, [24])
            self.assertTrue(self.c.stop_event.is_set())
            if flags == 0:
                return bytes(192)
            words = [
                0x4D325A32,
                flags,
                command,
                0,
                0,
                0xFFFFFFF0,
                183352 if flags & 2 else 0,
                5 if flags & 2 else 0,
                int(bool(flags & 2)),
                20 if flags & 4 else 0,
                16,
                0,
            ]
            return (
                arg
                + struct.pack("<12I", *words)
                + (startup or self.startup)
                + bytes(96)
            )

        self.board.fault = terminal
        return cap

    def refusal_trial(self, lost=True, *, mode="refusal"):
        """Retry at 3001 succeeds. Optionally lose a later primary at 5001."""
        cap = self.terminal_trial(with_stages=mode)
        append_refusal(self.board, self.startup, lost)
        return cap

    def late_trial(self):
        # M2I1 already froze on an old incoming command. R1 should still
        # join to the transport clock much later, after D1 also froze.
        cap = self.refusal_trial()
        b = self.board.bound
        w = self.board.counters
        ring = 3253 - 3239
        b[ring + 4 : ring + 8] = [4991, 8, 5003, 183000]
        i = ring + 8 + 27 * 18
        b[i + 7 : i + 11] = [1, 21, EARLY_FEEDBACK[0][1], 19909990]
        b[i + 14] = 6
        prior = b[i + 6]
        for row in range(28, 40):
            i = ring + 8 + row * 18
            b[i + 11 : i + 14] = [21, EARLY_FEEDBACK[0][1], prior]
            b[i + 14] |= 1
            b[i + 17] = 0
        seq = 157155
        start = (seq - 3000) * 10000
        r = 5306 - 3239
        b[r + 1 : r + 5] = [seq - 1, seq, seq + 1, 183000]
        for j in range(3):
            t = start + 10000 * (j - 1)
            b[r + 10 + j * 10 : r + 20 + j * 10] = [
                t + 2,
                t + 2,
                t + 3,
                t + 3,
                t + 3,
                t + 4,
                t - 100,
                t + 4,
                t + 4,
                t + 5,
            ]
        gate = 4202 - 3239 + 41
        b[gate] = seq
        b[gate + 2] = start + 100
        pos = 277 + 8 + 3 * 18
        w[pos] = w[135 + 82] = w[135 + 126] = seq
        w[pos + 3] = start + 100
        w[pos + 4] = start + 228
        w[pos + 6] = start + 164
        # rt02 event fields only. The internal clocks, gate and queue are
        # synthetic. The two return times do not span the full 4099 us.
        b[gate - 41 + 3] += 1
        b[gate + 4 : gate + 7] = [140, 1600, 518]
        b[gate + 11 : gate + 22] = [
            seq,
            0x30200,
            start + 100,
            1800,
            4090,
            0,
            513,
            7,
            8,
            25,
            25,
        ]
        b[9] += 1
        w[pos + 7] = 262 << 16
        w.update(enumerate([w[pos + i] for i in range(18)], pos + 18))
        w[pos + 19] = 0x30200
        w[pos + 21] = start + 1800
        w[pos + 22] = start + 4180
        w[pos + 24] = start + 1900
        w.update(enumerate([5, 4, 5], 277 + 3))
        w[135 + 10] = 4099
        w[135 + 15] = 3
        for off in (82, 126):
            w.update(enumerate([seq, 0x3030200, 0, (4099 << 16) | 262], 135 + off))
        return cap

    def test_refusal_clock_order(self):
        cap = self.late_trial()
        # Still ordered within R1, but the dispatch now predates check.
        self.board.bound[5306 - 3239 + 29] += 100
        with self.assertRaisesRegex(ValueError, "clock or counter regression"):
            cap.collect_and_stop(observe_terminal=True)
        self.server.result(1)
        self.assertEqual(self.terminal, [24])
        self.assertFalse(self.out.exists())

    def test_refusal_late(self):
        cap = self.late_trial()
        cap.collect_and_stop(observe_terminal=True)
        self.server.result(1)
        report = cap.export_stopped(self.out)
        self.assertEqual(report["refusal"]["refusal"], 157155)
        self.assertEqual(
            report["refusal"]["send"],
            {
                "attempts": 2,
                "check_to_attempt_us": 95,
                "first_attempt_to_last_return_us": 4080,
                "writable_bytes": [0, 0],
                "final_reason": 3,
            },
        )
        self.assertTrue(report["terminal_observation"]["adopted"])

    def link_trial(self, lost=True):
        import struct

        cap = self.refusal_trial(lost, mode="link")
        b = self.board.bound
        b.extend([0x4D324C31, b[9], b[5], 7, 8, 0, *struct.unpack("<4I", self.startup)])
        return cap

    def test_router_timing_archive(self):
        import m2_router_timing as timing
        from test_m2_router_pair import sample
        from test_m2_router_timing import packet

        cap = self.link_trial()
        cap.collect_and_stop(observe_terminal=True)
        self.server.result(1)
        cap.export_stopped(self.out)
        rows = [
            (i, 16, 10 * i, i, 10 * i + 1, 10 * i + 3, 10 * i + 4, 8)
            for i in range(1, 32)
        ]
        report = timing.review_stopped(
            self.out,
            cap.tag.hex,
            self.board.boot,
            startup=self.startup,
            before=sample(1),
            after=sample(31) | {"m2_ack_v1": packet(31, rows)},
        )
        self.assertEqual(
            [r["state"] for r in report["router_waiting"]], ["sent", "unknown", "sent"]
        )
        for hit in report["router_waiting"]:
            if hit["state"] == "unknown":
                self.assertNotIn("ack_to_write_ns", hit)
                continue
            self.assertEqual(hit["ack_to_write_ns"], 2)
            self.assertEqual(hit["through"], hit["segment"])

    def test_history_after_stop(self):
        from unittest.mock import Mock

        import m2_router_timing as timing
        from test_m2_router_pair import sample
        from test_m2_router_timing import sparse

        cap = self.link_trial()
        cap.collect_and_stop(observe_terminal=True)
        self.server.result(1)
        report = cap.export_stopped(self.out)
        need = timing.requested(report["segments"])
        bridge = Mock()
        bridge.call.return_value = sample(410000) | {"m2_ack_v2": sparse(410000, need)}
        kw = {"startup": self.startup, "before": sample(1)}
        args = (self.out, cap.tag.hex, self.board.boot)
        with self.assertRaises(ValueError):
            timing.collect_stopped(
                bridge, *args, **(kw | {"startup": self.startup[::-1]})
            )
        bridge.call.assert_not_called()
        answer = timing.collect_stopped(bridge, *args, **kw)
        bridge.call.assert_called_once()
        reviewed = timing.review_stopped(*args, **kw, after=answer)
        self.assertEqual(
            [a["state"] for a in reviewed["router_waiting"]],
            ["sent", "unknown", "sent"],
        )
        self.assertEqual(self.terminal, [24])

    def history_fixture(self, lost=True, *, clean=False):
        from unittest.mock import Mock

        import m2_router_timing as timing
        from test_m2_router_pair import sample
        from test_m2_router_timing import sparse

        cap = self.first_try_trial() if clean else self.link_trial(lost)
        cap.collect_and_stop(observe_terminal=True)
        self.server.result(1)
        report = cap.export_stopped(self.out)
        need = timing.requested(report["segments"])
        bridge = Mock()
        bridge.call.return_value = sample(410000) | {"m2_ack_v2": sparse(410000, need)}
        return (
            bridge,
            (self.out, self.out.with_suffix(".router"), cap.tag.hex, self.board.boot),
            {"startup": self.startup, "before": sample(1)},
        )

    def test_reopen_router_history(self):
        import json
        import subprocess
        import sys

        import m2_router_archive as archive
        from test_m2_router_pair import sample

        bridge, args, kw = self.history_fixture()
        path, extra, tag, boot = args
        original = path.read_bytes()
        digest = archive.collect(bridge, *args, **kw)
        self.assertIn("m2_ack_v2", bridge.call.return_value)
        with self.assertRaises(FileExistsError):
            archive.collect(bridge, *args, **kw)
        bridge.call.assert_called_once()
        self.assertEqual(path.read_bytes(), original)
        self.assertEqual(self.terminal, [24])
        code = """
import sys, json
sys.path.insert(0,sys.argv[1])
import m2_router_archive as archive
report = archive.review(*sys.argv[2:6], startup=bytes.fromhex(sys.argv[6]),
                        before=json.loads(sys.argv[7]), digest=sys.argv[8])
print(json.dumps([item['state'] for item in report['router_waiting']]))
"""
        result = subprocess.check_output(
            [
                sys.executable,
                "-B",
                "-c",
                code,
                str(Path(archive.__file__).parent),
                path,
                extra,
                tag,
                boot,
                self.startup.hex(),
                json.dumps(kw["before"]),
                digest,
            ]
        )
        self.assertEqual(json.loads(result), ["sent", "unknown", "sent"])
        with self.assertRaises(ValueError):
            archive.review(*args, digest=digest, startup=self.startup, before=sample(2))
        path.write_bytes(original + b"suffix")
        with self.assertRaisesRegex(ValueError, "changed stopped capture"):
            archive.review(*args, digest=digest, **kw)
        path.write_bytes(original)
        extra.write_bytes(extra.read_bytes()[:-1])
        with self.assertRaisesRegex(ValueError, "changed Router archive"):
            archive.review(*args, digest=digest, **kw)

    def test_history_failure_preserves_capture(self):
        import m2_router_archive as archive
        from test_m2_router_pair import sample

        bridge, args, kw = self.history_fixture()
        original = self.out.read_bytes()
        with self.assertRaisesRegex(ValueError, "different MCU baud"):
            archive.collect(
                bridge, *args, startup=self.startup, before=sample(1, 2000000)
            )
        bridge.call.assert_not_called()
        bridge.call.side_effect = TimeoutError()
        with self.assertRaises(TimeoutError):
            archive.collect(bridge, *args, **kw)
        bridge.call.assert_called_once()
        self.assertFalse(args[1].exists())
        self.assertEqual(self.out.read_bytes(), original)
        self.assertEqual(self.terminal, [24])

    def test_history_recovered_window(self):
        import m2_router_archive as archive

        bridge, args, kw = self.history_fixture(False)
        digest = archive.collect(bridge, *args, **kw)
        bridge.call.assert_called_once_with(
            "$/serial/stats",
            "m2_ack_v2",
            "1400000015000000160000001700000018000000",
            timeout=0.2,
        )
        report = archive.review(*args, digest=digest, **kw)
        self.assertEqual([a["seq"] for a in report["router_waiting"]], [3001, 3001])
        self.assertEqual(report["router_retention"]["oldest_requested"], 20)
        self.assertEqual(report["router_retention"]["commits_before_overwrite"], 114307)

    def test_history_clean_window(self):
        import m2_router_archive as archive

        bridge, args, kw = self.history_fixture(clean=True)
        digest = archive.collect(bridge, *args, **kw)
        bridge.call.assert_called_once_with(
            "$/serial/stats", "m2_ack_v2", "", timeout=0.2
        )
        report = archive.review(*args, digest=digest, **kw)
        self.assertEqual(report["router_waiting"], [])
        self.assertIsNone(report["router_retention"]["commits_before_overwrite"])

    def test_history_capture_replaced_during_query(self):
        import m2_router_archive as archive

        bridge, args, kw = self.history_fixture()

        def changed(*a, **k):
            self.out.write_bytes(self.out.read_bytes() + b"changed")
            return bridge.call.return_value

        bridge.call.side_effect = changed
        with self.assertRaisesRegex(ValueError, "changed stopped capture"):
            archive.collect(bridge, *args, **kw)
        bridge.call.assert_called_once()
        self.assertFalse(args[1].exists())
        self.assertEqual(self.terminal, [24])

    def test_history_publication_race(self):
        import m2_router_archive as archive

        bridge, args, kw = self.history_fixture()

        def other_writer(*a, **k):
            args[1].write_bytes(b"other")
            return bridge.call.return_value

        bridge.call.side_effect = other_writer
        with self.assertRaises(FileExistsError):
            archive.collect(bridge, *args, **kw)
        self.assertEqual(args[1].read_bytes(), b"other")
        bridge.call.assert_called_once()

    def test_link_stats_archive(self):
        import m2_router_pair
        from test_m2_router_pair import sample

        cap = self.link_trial(False)
        cap.collect_and_stop(observe_terminal=True)
        self.server.result(1)
        expected = cap.export_stopped(self.out)

        def review(rate):
            return m2_router_pair.review_stopped(
                self.out,
                cap.tag.hex,
                self.board.boot,
                startup=self.startup,
                before=sample(1, rate),
                after=sample(2, rate),
            )

        self.assertEqual(review(1000000), expected)
        with self.assertRaisesRegex(ValueError, "different MCU baud"):
            review(2000000)

    def test_link_archive(self):
        import json
        import zipfile

        cap = self.link_trial()
        result = cap.collect_and_stop(observe_terminal=True)
        self.server.result(1)
        self.assertEqual(self.terminal, [24])
        self.assertEqual(self.board.packets[-5:-3], [(5346, 10)] * 2)
        result["link"]["words"][0] = 0
        report = cap.export_stopped(self.out)
        self.assertEqual(report["link"]["lock_samples"], 3)
        self.assertFalse(report["link"]["hardware_clearance"])
        self.assertTrue(report["terminal_observation"]["adopted"])
        self.assertEqual(report["refusal"]["status"], "covered")

        def review(mode="link", ids=(7, 8)):
            return binding.review_stopped(
                self.out,
                cap.tag.hex,
                self.board.boot,
                startup=self.startup,
                segment_links=ids,
                require_observation=True,
                with_stages=mode,
            )

        self.assertEqual(review(), report)
        with self.assertRaises(ValueError):
            review("refusal")
        with self.assertRaises(ValueError):
            review(ids=(8, 7))
        with zipfile.ZipFile(self.out) as z:
            original = z.read("receipt.json")
            raw = z.read("host.bin")
        for i in [None, *range(10)]:
            receipt = json.loads(original)
            if i is None:
                del receipt["link"]
            else:
                receipt["link"][i] ^= 1
            receipt.pop("bundle_sha256")
            receipt["bundle_sha256"] = binding._digest(receipt)
            with zipfile.ZipFile(self.out, "w") as z:
                z.writestr("host.bin", raw)
                z.writestr("receipt.json", json.dumps(receipt))
            with self.subTest(i=i), self.assertRaises(ValueError):
                review()

    def first_try_trial(self):
        cap = self.link_trial(False)
        # Two primary successes. Neither W1 nor G2 retains a retry row.
        self.board.counters.update(enumerate([0, 0, 2, 2, 0, 0, 0], 135 + 11))
        self.board.counters.update(enumerate([0] * 4, 135 + 78))
        self.board.counters.update(enumerate([2, 0, 0], 277 + 3))
        self.board.bound[4202 - 3239 + 3] = 0
        return cap

    def test_link_without_retries(self):
        cap = self.first_try_trial()
        cap.collect_and_stop(observe_terminal=True)
        self.server.result(1)
        report = cap.export_stopped(self.out)
        self.assertEqual(report["link"]["lock_samples"], 2)
        self.assertEqual(report["refusal"]["status"], "no_refusal")
        self.assertEqual(self.terminal, [24])

    def test_link_changed(self):
        cap = self.link_trial(False)

        def change(ordinal, arg, reply):
            if self.board.packets.count((5346, 10)) == 2:
                data = bytearray(reply)
                data[-40 * 4 + 4 * 3] ^= 1
                return bytes(data)
            return reply

        self.board.fault = change
        with self.assertRaisesRegex(ValueError, "unstable L1"):
            cap.collect_and_stop(observe_terminal=True)
        self.server.result(1)
        self.assertEqual(self.terminal, [24])
        self.assertFalse(self.out.exists())

    def test_refusal_archive(self):
        import json
        import zipfile

        cap = self.refusal_trial()
        result = cap.collect_and_stop(observe_terminal=True)
        self.server.result(1)
        self.assertEqual(self.terminal, [24])
        self.assertEqual(
            self.board.packets[-7:],
            [(5266, 40)] * 2 + [(5306, 40)] * 2 + [(3239, 14), (3239, 1), (4186, 16)],
        )
        result["refusal"]["words"][0] = 0
        report = cap.export_stopped(self.out)
        self.assertEqual(report["refusal"]["status"], "covered")
        self.assertEqual(
            [r["seq"] for r in report["refusal"]["rows"]], [5000, 5001, 5002]
        )
        self.assertTrue(report["terminal_observation"]["adopted"])
        self.assertFalse(report["refusal"]["hardware_clearance"])

        def review(mode="refusal"):
            return binding.review_stopped(
                self.out,
                cap.tag.hex,
                self.board.boot,
                startup=self.startup,
                segment_links=(7, 8),
                require_observation=True,
                with_stages=mode,
            )

        self.assertEqual(review(), report)
        with self.assertRaises(ValueError):
            review(True)
        with zipfile.ZipFile(self.out) as z:
            original = z.read("receipt.json")
            raw = z.read("host.bin")
        for index in (None, 2, 6, 26, 29):
            receipt = json.loads(original)
            if index is None:
                del receipt["refusal"]
            else:
                receipt["refusal"][index] += 1
            receipt.pop("bundle_sha256")
            receipt["bundle_sha256"] = binding._digest(receipt)
            with zipfile.ZipFile(self.out, "w") as z:
                z.writestr("host.bin", raw)
                z.writestr("receipt.json", json.dumps(receipt))
            with self.assertRaises(ValueError):
                review()

    def test_refusal_recovered(self):
        cap = self.refusal_trial(False)
        cap.collect_and_stop(observe_terminal=True)
        self.server.result(1)
        report = cap.export_stopped(self.out)
        self.assertEqual(report["refusal"]["status"], "no_refusal")
        self.assertEqual(report["refusal"]["rows"], [])
        self.assertEqual(self.terminal, [24])

    def test_refusal_changed(self):
        cap = self.refusal_trial()

        def change(ordinal, arg, reply):
            if self.board.packets.count((5306, 40)) == 2:
                return reply[:-1] + bytes([reply[-1] ^ 1])
            return reply

        self.board.fault = change
        with self.assertRaisesRegex(ValueError, "unstable refusal timing"):
            cap.collect_and_stop(observe_terminal=True)
        self.server.result(1)
        self.assertEqual(self.terminal, [24])
        self.assertFalse(self.out.exists())

    def test_joint_stage_terminal(self):
        import json
        import zipfile

        cap = self.terminal_trial(with_stages=True)
        result = cap.collect_and_stop(observe_terminal=True)
        self.server.result(1)
        self.assertEqual(self.terminal, [24])
        self.assertEqual(
            self.board.packets[-5:],
            [(5266, 40)] * 2 + [(3239, 14), (3239, 1), (4186, 16)],
        )
        result["stages"]["words"][0] = 0
        report = cap.export_stopped(self.out)
        self.assertEqual(report["stages"]["cross_checked_ticks"], [5001, 5002, 5003])
        self.assertEqual(report["stages"]["rows"][1]["age_us"], 10104)
        self.assertTrue(report["terminal_observation"]["adopted"])
        self.assertFalse(report["stages"]["hardware_clearance"])
        self.assertEqual(report["mcu_source"], readout.stages().STAMP.decode())
        args = {
            "startup": self.startup,
            "segment_links": (7, 8),
            "require_observation": True,
        }

        def review(**changes):
            return binding.review_stopped(
                self.out, cap.tag.hex, self.board.boot, **(args | changes)
            )

        self.assertEqual(review(with_stages=True), report)
        with self.assertRaisesRegex(ValueError, "stage mode"):
            review()
        with self.assertRaises(ValueError):
            review(with_stages=True, segment_links=(8, 7))
        with zipfile.ZipFile(self.out) as z:
            original = z.read("receipt.json")
            raw = z.read("host.bin")
        for field, index in (("stages", 6), ("stages", 19), ("segments", 4)):
            receipt = json.loads(original)
            receipt[field][index] += 1
            receipt.pop("bundle_sha256")
            receipt["bundle_sha256"] = binding._digest(receipt)
            with zipfile.ZipFile(self.out, "w") as z:
                z.writestr("host.bin", raw)
                z.writestr("receipt.json", json.dumps(receipt))
            with self.assertRaises(ValueError):
                review(with_stages=True)

    def test_joint_stage_changed_page(self):
        cap = self.start_trial(segment_links=(7, 8), with_stages=True)

        def change(ordinal, arg, reply):
            if self.board.packets.count((5266, 40)) == 2:
                return reply[:-1] + bytes([reply[-1] ^ 1])
            return reply

        self.board.fault = change
        with self.assertRaisesRegex(ValueError, "unstable stage timing"):
            cap.collect_and_stop(observe_terminal=True)
        self.server.result(1)
        self.assertEqual(self.terminal, [24])
        self.assertFalse(self.out.exists())

    def test_segment_terminal_adoption(self):
        cap = self.terminal_trial()
        cap.collect_and_stop(observe_terminal=True)
        self.server.result(1)
        self.assertTrue(cap.rpc.closed)
        self.assertEqual(self.board.packets.count((4186, 16)), 1)
        report = cap.export_stopped(self.out)
        obs = report["terminal_observation"]
        self.assertTrue(obs["adopted"])
        self.assertEqual(obs["rx_to_adoption_us"], 36)
        self.assertEqual(obs["rx_to_pick_us"], 21)
        self.assertFalse(obs["request_identity_verified"])
        self.assertFalse(report["terminal"]["mcu_consumption_verified"])
        self.assertEqual(
            binding.review_stopped(
                self.out,
                cap.tag.hex,
                self.board.boot,
                startup=self.startup,
                segment_links=(7, 8),
            ),
            report,
        )
        with self.assertRaises(RuntimeError):
            cap.rpc.terminal_page()
        self.assertEqual(self.terminal, [24])

    def test_segment_terminal_wrong_number(self):
        cap = self.terminal_trial(command=23)
        with self.assertRaisesRegex(ValueError, "wrong terminal record"):
            cap.collect_and_stop(observe_terminal=True)
        self.server.result(1)
        self.assertTrue(cap.rpc.closed)
        self.assertEqual(self.terminal, [24])

    def test_segment_terminal_rehashed_ordinal(self):
        import json
        import zipfile

        cap = self.terminal_trial()
        cap.collect_and_stop(observe_terminal=True)
        self.server.result(1)
        cap.export_stopped(self.out)
        with zipfile.ZipFile(self.out) as z:
            receipt = json.loads(z.read("receipt.json"))
            raw = z.read("host.bin")
        rec = receipt["terminal_observation"]
        data = bytearray.fromhex(rec["page"])
        data[20] ^= 1
        rec["page"] = data.hex()
        for expected in ("wrong page", "missing terminal observation"):
            receipt.pop("bundle_sha256")
            receipt["bundle_sha256"] = binding._digest(receipt)
            with zipfile.ZipFile(self.out, "w") as z:
                z.writestr("host.bin", raw)
                z.writestr("receipt.json", json.dumps(receipt))
            with self.assertRaisesRegex(ValueError, expected):
                binding.review_stopped(
                    self.out,
                    cap.tag.hex,
                    self.board.boot,
                    startup=self.startup,
                    segment_links=(7, 8),
                    require_observation=True,
                )
            receipt.pop("terminal_observation", None)

    def test_segment_terminal_unavailable(self):
        cap = self.terminal_trial(0)
        cap.collect_and_stop(observe_terminal=True)
        self.server.result(1)
        report = cap.export_stopped(self.out)
        self.assertEqual(report["terminal_observation"]["status"], "no_snapshot")
        self.assertFalse(report["terminal"]["physical_release_verified"])

    def test_segment_terminal_overwritten(self):
        cap = self.terminal_trial(57)
        cap.collect_and_stop(observe_terminal=True)
        self.server.result(1)
        obs = cap.export_stopped(self.out)["terminal_observation"]
        self.assertTrue(obs["overwritten"] and obs["repeated_zero"])
        self.assertFalse(obs["adopted"])

    def test_segment_terminal_reboot(self):
        cap = self.terminal_trial(startup=bytes(range(16, 32)))
        with self.assertRaisesRegex(ValueError, "wrong terminal record"):
            cap.collect_and_stop(observe_terminal=True)
        self.server.result(1)
        with self.assertRaisesRegex(ValueError, "incomplete"):
            cap.export_stopped(self.out)
        self.assertFalse(self.out.exists())
        self.assertEqual(self.terminal, [24])

    def test_segment_export_and_replay(self):
        links = (7, 8)
        cap = self.start_trial(segment_links=links)
        cap.collect_and_stop()
        self.server.result(1)
        report = cap.export_stopped(self.out)
        self.assertEqual(report["mcu_source"], readout.segments().STAMP.decode())
        self.assertEqual(
            [r.get("allocated") for r in report["segments"]], [24, None, 24]
        )
        self.assertFalse(report["terminal"]["mcu_consumption_verified"])
        self.assertEqual(
            self.board.packets[-5:],
            [(4210, 33), (4202, 40), (4242, 1), (3239, 14), (3239, 1)],
        )
        for startup, pair in [
            (None, None),
            (self.startup[::-1], links),
            (self.startup, links[::-1]),
        ]:
            with self.assertRaises(ValueError):
                binding.review_stopped(
                    self.out,
                    cap.tag.hex,
                    self.board.boot,
                    startup=startup,
                    segment_links=pair,
                )

    def test_segment_wrong_rate_count(self):
        cap = self.start_trial(segment_links=(7, 8))
        # Three attempts, but the middle attempt never obtained the lock.
        self.board.bound[9] = 3
        with self.assertRaisesRegex(ValueError, "capture generation"):
            cap.collect_and_stop()
        self.server.result(1)
        self.assertFalse(self.out.exists())

    def test_segment_changed_second_read(self):
        cap = self.start_trial(segment_links=(7, 8))

        def mix(index, arg, response):
            if self.board.packets[-1] == (4202, 40):
                return response[:48] + bytes([response[48] ^ 1]) + response[49:]
            return response

        self.board.fault = mix
        with self.assertRaisesRegex(ValueError, "unstable M2G2"):
            cap.collect_and_stop()
        self.server.result(1)
        self.assertFalse(self.out.exists())

    def test_segment_wrong_connection(self):
        cap = self.start_trial(segment_links=(8, 7))
        with self.assertRaisesRegex(ValueError, "different link"):
            cap.collect_and_stop()
        self.server.result(1)
        self.assertTrue(cap.rpc.closed)
        self.assertFalse(self.out.exists())

    def test_unbound_worker_wakes_without_sending(self):
        from m2_bundle_rehearsal import staged_fixture

        f = staged_fixture(self.trial, self.files)
        dispatched = threading.Event()
        dispatch = f.timer.dispatch

        def observe(requested):
            delay = dispatch(requested)
            dispatched.set()
            return delay

        f.timer.dispatch = observe

        def worker():
            f.time.now = 1_000_001_000
            f.timer.worker()

        thread = threading.Thread(target=worker, daemon=True)
        thread.start()
        try:
            f.receive(3000, 1, 1_000_000_000, 100)
            self.assertTrue(dispatched.wait(1))
            self.assertIsNone(f.timer.slot)
            self.assertFalse(f.sent)
        finally:
            f.c.stop_event.set()
            f.timer.event.set()
            thread.join(1)
        self.assertFalse(thread.is_alive())
        self.assertIsNone(f.timer.error)

    def test_review_rejects_substituted_source_after_rehash(self):
        import json
        import zipfile

        cap = self.start_trial()
        cap.collect_and_stop()
        self.server.result(1)
        cap.export_stopped(self.out)
        with zipfile.ZipFile(self.out) as z:
            receipt = json.loads(z.read("receipt.json"))
            raw = z.read("host.bin")
        receipt["binding_reply"] = receipt["binding_reply"][:40] + bytes(64).hex()
        receipt.pop("bundle_sha256")
        receipt["bundle_sha256"] = binding._digest(receipt)
        with zipfile.ZipFile(self.out, "w") as z:
            z.writestr("host.bin", raw)
            z.writestr("receipt.json", json.dumps(receipt))
        with self.assertRaisesRegex(ValueError, "different MCU"):
            binding.review_stopped(self.out, cap.tag.hex, self.board.boot)

    def test_transport_replaced_during_terminal_page(self):
        cap = self.terminal_trial()
        with (
            patch.object(self.c._m2_fence, "terminal_current", side_effect=[True, False]),
            self.assertRaisesRegex(ValueError, "terminal transport changed"),
        ):
            cap.collect_and_stop(observe_terminal=True)
        with self.assertRaises(ValueError):
            cap.export_stopped(self.out)
        self.assertFalse(self.out.exists())

    def test_bound_callbacks_and_single_terminal(self):
        cap = self.start_trial()
        cap.collect()
        self.server.result(1)
        with self.assertRaisesRegex(ValueError, "terminal"):
            cap.export_stopped(self.out)
        with self.assertRaisesRegex(ValueError, "terminal"):
            cap.export(self.out)
        self.c.stop()
        self.c.stop()
        self.assertEqual(self.terminal, [24])
        with self.assertRaises(self.c._m2_stopping):
            self.c._send_motion_locked(self.c.feedback, 0, ())
        self.assertEqual(len(self.fixture.sent), 3)
        self.out.write_bytes(b"previous")
        with self.assertRaises(FileExistsError):
            cap.export_stopped(self.out)
        self.assertEqual(self.out.read_bytes(), b"previous")
        fresh = self.out.with_name("new.zip")
        report = cap.export_stopped(fresh)
        self.assertEqual(report["mcu_source"], readout.SOURCE_ID.decode())
        self.assertEqual(report["terminal"]["command"], 24)
        self.assertFalse(report["terminal"]["physical_release_verified"])
        self.assertIs(report["terminal"]["peer_receipt_verified"], False)
        self.assertIs(report["terminal"]["mcu_consumption_verified"], False)
        self.assertEqual(
            report, binding.review_stopped(fresh, cap.tag.hex, self.board.boot)
        )
        with self.assertRaisesRegex(ValueError, "different trial"):
            binding.review_stopped(fresh, "f" * 32, self.board.boot)
        with self.assertRaisesRegex(ValueError, "different trial"):
            binding.review_stopped(fresh, cap.tag.hex, "other")
        with self.assertRaisesRegex(ValueError, "already published"):
            cap.export_stopped(self.out)

    def test_cancel_at_publication(self):
        cap = self.start_trial()
        cap.collect_and_stop()
        self.server.result(1)

        def interrupt():
            raise InterruptedError("signal")

        with self.assertRaises(InterruptedError):
            cap.export_stopped(self.out, check_publish=interrupt)
        self.assertFalse(self.out.exists())
        self.assertEqual(self.terminal, [24])

    def test_no_second_policy_sender(self):
        cap = self.start_trial()
        with self.c.lock, self.assertRaises(self.c._m2_stopping):
            self.c._send_motion_locked(self.c.feedback, 0, self.c.feedback.targets)
        self.assertTrue(self.c.stop_event.is_set())
        self.assertEqual(len(self.fixture.sent), 3)
        cap.close()
        self.server.result(1)
        self.c.stop()
        self.assertEqual(self.terminal, [24])

    def test_notify_error(self):
        cap = self.start_trial("notify")
        cap.collect()
        with self.assertRaises(OSError):
            self.c.stop()
        with self.assertRaisesRegex(RuntimeError, "previous terminal"):
            self.c.stop()
        with self.assertRaisesRegex(ValueError, "terminal"):
            cap.export_stopped(self.out)
        self.assertEqual(self.terminal, [24])
        self.assertFalse(self.out.exists())

    def test_disconnect(self):
        cap = self.start_trial("disconnect")
        with self.assertRaises(ConnectionError):
            cap.collect_and_stop()
        self.assertEqual(self.terminal, [24])
        self.server.result(1)
        with self.assertRaisesRegex(ValueError, "missing attached"):
            cap.export_stopped(self.out)
        self.assertFalse(self.out.exists())

    def test_stop_inside_page(self):
        cap = self.start_trial("interrupt")
        with self.assertRaisesRegex(RuntimeError, "stopped"):
            cap.collect()
        self.assertTrue(cap.rpc.closed)
        self.assertEqual(self.terminal, [24])
        with self.assertRaisesRegex(ValueError, "missing attached"):
            cap.export_stopped(self.out)
        self.assertFalse(self.out.exists())

    def test_restart_during_publication(self):
        import uuid

        cap = self.start_trial()
        cap.collect_and_stop()
        original = binding.review_stopped

        def reboot(*args, **kwargs):
            report = original(*args, **kwargs)
            self.board.boot = str(uuid.uuid4())
            return report

        with (
            patch.object(binding, "review_stopped", side_effect=reboot),
            self.assertRaisesRegex(ValueError, "host restarted"),
        ):
            cap.export_stopped(self.out)
        self.assertFalse(self.out.exists())

    def test_changed_epoch_after_stop(self):
        cap = self.start_trial()
        cap.collect_and_stop()
        self.c.trace_epoch += 1
        with self.assertRaisesRegex(ValueError, "epoch changed"):
            cap.export_stopped(self.out)
        self.assertFalse(self.out.exists())

    def test_interrupted_archive_retries_without_resending(self):
        cap = self.start_trial()
        cap.collect_and_stop()
        with (
            patch.object(binding.os, "fsync", side_effect=OSError("disk full")),
            self.assertRaisesRegex(OSError, "disk full"),
        ):
            cap.export_stopped(self.out)
        self.assertFalse(self.out.exists())
        self.assertFalse(cap.export_stopped(self.out)["hardware_clearance"])
        self.assertEqual(self.terminal, [24])


class TerminalEvidenceTest(unittest.TestCase):
    def test_normalize_legacy(self):
        legacy = {
            "command": 0,
            "notify_returned": True,
            "physical_release_verified": False,
        }
        current = binding.terminal_evidence(legacy, 0xFFFFFFFF)
        self.assertEqual(len(legacy), 3)
        self.assertIs(current["peer_receipt_verified"], False)
        self.assertIs(current["mcu_consumption_verified"], False)
        self.assertEqual(binding.terminal_evidence(current, 0xFFFFFFFF), current)

    def test_host_cannot_certify_delivery(self):
        legacy = {
            "command": 2,
            "notify_returned": True,
            "physical_release_verified": False,
        }
        current = binding.terminal_evidence(legacy, 1)
        written = current | {"local_write": "complete"}
        self.assertEqual(binding.terminal_evidence(written, 1), written)
        for invalid in (
            legacy | {"local_write": "complete"},
            current | {"local_write": True},
            current | {"local_write": "failed"},
            written | {"peer_receipt_verified": True},
            legacy | {"peer_receipt_verified": False},
            current | {"delivered": True},
            current | {"peer_receipt_verified": True},
            current | {"mcu_consumption_verified": True},
            current | {"mcu_consumption_verified": 0},
            current | {"physical_release_verified": True},
        ):
            with self.assertRaisesRegex(ValueError, "terminal evidence"):
                binding.terminal_evidence(invalid, 1)
