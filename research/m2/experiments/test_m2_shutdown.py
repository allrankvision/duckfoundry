"""Host timing format and simulated peer checks. No controller or hardware."""

import tempfile
import threading
import unittest
from pathlib import Path
from types import SimpleNamespace as NS

import m2_host_timing as host
from verify_m2_stream import check_peer


class ShutdownTests(unittest.TestCase):
    def setUp(self):
        self.c = NS(
            lock=threading.RLock(),
            stop_event=threading.Event(),
            mode="shadow",
            generation=3,
            trace_epoch=2,
            arm_pending=False,
            seq=0,
            feedback=NS(seq=3000, sample_us=234, enabled=False),
            bridge=object(),
            rx_time=0.001,
        )
        self.trace = host.Trace(self.c.lock, 10, ns=lambda: self.now, owner=self.c)

    def start(self, terminal=True):
        if terminal:
            self.log = self.trace.expect_stop()
        self.now = self.stamp = 1_000_000
        with self.trace.visit(self.c, host.RX, self.now) as m:
            m.frame = self.c.feedback
            m.point = m.begin = m.end = self.now
            m.outcome = host.PUBLISHED
        self.now += 1000
        with self.trace.visit(self.c, host.TX, self.now) as m:
            m.frame = self.c.feedback
            m.point = m.begin = m.end = self.now
            m.outcome = host.SENT
            m.command = self.c.seq = 1
            self.gate = m.point + 14_000_000

    def stop(self, returned=True):
        self.now += 1000
        self.c.stop_event.set()
        with self.c.lock:
            prev = self.c.mode
            self.c.mode = "off"
            self.c.generation += 1
            self.c.seq += 1
            if returned:
                log = self.log
                log.requested = log.signalled = log.acquired = self.now
                log.begin = log.end = self.now + 1
                log.notified(self.c, self.trace.count, prev, self.c.arm_pending, False)
                log.low = self.now + 2
        if returned:
            log.returned = self.now + 3

    def reject(self):
        self.now += 1000
        with self.trace.visit(self.c, host.TX, self.now) as m:
            m.frame = self.c.feedback
            m.point = self.now
            m.gate = self.gate

    def test_legacy_off_is_still_unsafe(self):
        self.start(False)
        self.stop(False)
        self.reject()
        data = self.trace.seal()
        self.assertEqual(data[:4], b"M2H1")
        with self.assertRaisesRegex(ValueError, "invalid session"):
            host.decode(data)

    def test_no_notify_return_never_exports(self):
        self.start()
        self.stop(False)
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "host.bin"
            with self.assertRaisesRegex(ValueError, "incomplete M2H2"):
                self.trace.export(out)
            self.assertFalse(out.exists())

    def test_changed_session_fails_closed(self):
        for key, value in (
            ("bridge", object()),
            ("trace_epoch", 3),
            ("mode", "shadow"),
            ("stop_event", threading.Event()),
            ("arm_pending", True),
        ):
            with self.subTest(key=key):
                self.setUp()
                self.start()
                self.stop()
                setattr(self.c, key, value)
                self.reject()
                with self.assertRaises(ValueError):
                    host.decode(self.trace.seal())

    def test_two_stops_or_two_worker_returns_fail(self):
        self.start()
        self.stop()
        self.stop()
        with self.assertRaises(ValueError):
            host.decode(self.trace.seal())
        self.setUp()
        self.start()
        self.stop()
        self.reject()
        self.reject()
        with self.assertRaisesRegex(ValueError, "duplicate"):
            host.decode(self.trace.seal())

    def test_only_a_preexisting_rx_may_finish(self):
        self.start()
        self.stop()
        self.now += 1000
        with self.trace.visit(self.c, host.RX, self.log.requested - 1):
            pass
        self.reject()
        data = self.trace.seal()
        rows = host.decode(data)
        self.assertEqual(
            [r.unsafe for r in rows], [0, 0, host.AFTER_STOP, host.AFTER_STOP]
        )
        rx = rows[2]._replace(requested=self.now - 1000, rx_ns=self.now - 1000)
        pos = host.HEAD.size + 2 * host.ROW.size
        with self.assertRaisesRegex(ValueError, "activity after stop"):
            host.decode(data[:pos] + host.ROW.pack(*rx) + data[pos + host.ROW.size :])

    def test_strict_footer_and_rejection(self):
        self.start()
        self.stop()
        self.reject()
        data = self.trace.seal()
        rows = host.decode(data)
        self.assertEqual(
            [r.outcome for r in rows], [host.PUBLISHED, host.SENT, host.REJECTED]
        )
        end = len(data) - host.FOOT.size
        stop = host.Stop(*host.FOOT.unpack_from(data, end))
        for diff in (
            {"command": 7},
            {"boundary": 1},
            {"boundary": 3},
            {"epoch": 1},
            {"returned": 0},
            {"acquired": 0},
        ):
            with self.subTest(diff=diff), self.assertRaises(ValueError):
                host.decode(data[:end] + host.FOOT.pack(*stop._replace(**diff)))
        for diff in (
            {"unsafe": 1},
            {"unsafe": 0},
            {"gate": 0},
            {"source": 0},
            {"command": 3},
            {"outcome": host.SENT},
            {"outcome": host.DEFERRED},
        ):
            with self.subTest(diff=diff), self.assertRaises(ValueError):
                host.decode(
                    data[: end - host.ROW.size]
                    + host.ROW.pack(*rows[-1]._replace(**diff))
                    + data[end:]
                )
        for bad in (data[:end], data[:-1], data + b"x", b"M2H1" + data[4:end]):
            with self.assertRaises(ValueError):
                host.decode(bad)

    def test_peer_must_take_same_terminal_command(self):
        self.start()
        self.stop()
        data = self.trace.seal()
        rows = host.decode(data)
        stop = host.Stop(*host.FOOT.unpack_from(data, -host.FOOT.size))
        raw = "rx,5,1,234,0\nrx,6,2,0,1\nstop,9,2,2\nsummary,0\n"
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "mcu.csv"
            path.write_text(raw)
            self.assertEqual(check_peer(path, rows, stop)["batch"], 2)
            refresh = (
                "registered,1500,1,0\nrx,5000,1,234,0\nrx,6000,2,0,1\n"
                "registered,8000,7,0\nstop,9000,2,2\nsummary,0\n"
            )
            path.write_text(refresh)
            self.assertEqual(check_peer(path, rows, stop)["batch"], 2)
            for invalid in (
                "registered,8000,7,1",
                "registered,8000,1,0",
                "registered,9100,7,0",
                "registered,5000,4,0",
                "registered,8000,9,0",
                "tick,8000,7,0",
            ):
                path.write_text(refresh.replace("registered,8000,7,0", invalid))
                with self.assertRaises(AssertionError):
                    check_peer(path, rows, stop)
            for before, after in (
                ("234", "233"),
                ("6,2,0", "6,3,0"),
                ("9,2,2", "9,2,1"),
                ("9,2,2", "9,5,2"),
                ("9,2,2", "4,2,2"),
            ):
                path.write_text(raw.replace(before, after))
                with self.assertRaises(AssertionError):
                    check_peer(path, rows, stop)
