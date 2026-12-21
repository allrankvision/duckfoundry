"""Synthetic tests of M2H1 / M2C1 and the combined read budget. No board access."""

import hashlib
import tempfile
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace as NS
from unittest.mock import patch

import m2_consume_reader as mcu
import m2_host_timing as host
import m2_window_reader as window
from test_m2_window_reader import sample


def words(n=2, session=0):
    # All writes precede the first take; event order resolves equal times.
    raw = mcu.SIGNATURE + [n, 64, 0, 0, n + 64]
    for i in range(n):
        raw.extend([i + 1, 21 + i, 1 + i, 90, 92, 100, session, 0])
    for i in range(64):
        t = i * 10000 + 100
        raw.extend([n + i + 1, 3000 + i, t - 30, t - 20, t])
        raw.extend(
            [n, n, 20 + n, t + 10, 7, session]
            if not i and n
            else [0, 0, 0, 0, 4, session]
        )
    return raw


def host_trace(limit=4):
    lock = threading.RLock()
    c = NS(trace_epoch=1, mode="shadow", arm_pending=False, lock=lock)
    trace = host.Trace(lock, limit, lambda: now)
    for i in range(2):
        now = 10_000_000_000 + i * 14_000_000
        c.rx_time = now / 1e9
        frame = NS(seq=100 + 2 * i, sample_us=1 + i, enabled=False)
        with trace.visit(c, host.RX, now) as mark:
            mark.frame = frame
            mark.outcome = host.PUBLISHED
            mark.point = mark.begin = mark.end = now
        with trace.visit(c, host.TX, now) as mark:
            mark.frame = frame
            mark.point = mark.begin = mark.end = now
            mark.command = 21 + i
            mark.outcome = host.SENT
            mark.gate = now if i else 0
    return trace.seal()


class FreezeTests(unittest.TestCase):
    def setUp(self):
        self.c = NS(
            trace_epoch=1, mode="shadow", arm_pending=False, lock=threading.RLock()
        )
        self.trace = host.Trace(self.c.lock, 4, lambda: 100)
        self.record()

    def record(self):
        with self.trace.visit(self.c, host.RX, 100):
            pass

    def test_waiting_and_post_release_visits_block_seal(self):
        # Every attempt starts with a valid prefix. Pausing before acquisition
        # and after release also catches an implementation checking lock state.
        def check_pause(paused_call):
            paused = threading.Event()
            proceed = threading.Event()
            calls = 0

            def now():
                nonlocal calls
                calls += 1
                if calls == paused_call:
                    self.assertFalse(self.c.lock._is_owned())
                    paused.set()
                    self.assertTrue(proceed.wait(3))
                return 100

            self.trace.ns = now
            with ThreadPoolExecutor(max_workers=1) as pool:
                work = pool.submit(self.record)
                try:
                    self.assertTrue(paused.wait(3))
                    with self.assertRaisesRegex(ValueError, "in flight"):
                        self.trace.seal()
                finally:
                    proceed.set()
                work.result(3)

        check_pause(1)
        check_pause(4)
        data = self.trace.seal()
        self.assertEqual(len(host.decode(data)), 3)
        with self.assertRaisesRegex(ValueError, "already sealed"):
            self.record()
        self.assertIs(self.trace.seal(), data)

    def test_aborted_entry_invalidates_prefix(self):
        self.trace.ns = lambda: 1 / 0
        with self.assertRaises(ZeroDivisionError):
            self.record()
        with self.assertRaisesRegex(ValueError, "incomplete"):
            host.decode(self.trace.seal())

    def test_export_after_readback_only(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "host.bin"
            with (
                patch.object(Path, "read_bytes", return_value=b"truncated"),
                self.assertRaisesRegex(ValueError, "readback"),
            ):
                self.trace.export(path)
            self.assertFalse(path.exists())
            with (
                patch.object(host.os, "fsync", side_effect=OSError),
                self.assertRaises(OSError),
            ):
                self.trace.export(path)
            self.assertEqual(list(Path(directory).iterdir()), [])
            result = self.trace.export(path)
            data = self.trace.seal()
            self.assertEqual(path.read_bytes(), data)
            self.assertEqual(
                result,
                {
                    "rows": 1,
                    "bytes": len(data),
                    "sha256": hashlib.sha256(data).hexdigest(),
                },
            )
            with self.assertRaises(FileExistsError):
                self.trace.export(path)
            self.assertEqual(path.read_bytes(), data)

    def test_different_sessions_can_share_keys_without_boot_proof(self):
        for session in (0, 1):
            link = mcu.correlate(host_trace(), words(session=session))
            self.assertEqual(len(link["matched"]), 2)
            self.assertFalse(link["eligible_for_acceptance"])


class RecordTests(unittest.TestCase):
    def test_overwrite_and_unclassified(self):
        paired = mcu.correlate(host_trace(), words())
        self.assertEqual([r["tick"] for r in paired["matched"]], [None, 3000])
        self.assertEqual(paired["unclassified"], [])
        self.assertEqual(mcu.correlate(host_trace(), words(1))["unclassified"], [22])
        self.assertEqual(
            mcu.correlate(host_trace(), words(0))["unclassified"], [21, 22]
        )
        for offset in (11, 12):
            value = words()
            value[offset] += 1
            with self.assertRaisesRegex(ValueError, "missing dispatch"):
                mcu.correlate(host_trace(), value)

    def test_invalid_mcu(self):
        for i in (
            0,
            1,
            2,
            3,
            4,
            5,
            6,
            7,
            8,
            9,
            10,
            16,
            17,
            18,
            26,
            27,
            31,
            32,
            33,
            35,
            36,
            44,
        ):
            raw = words()
            raw[i] ^= 1
            with self.subTest(i=i), self.assertRaises(ValueError):
                mcu.decode(raw)
        for i, bad in [
            (13, 93),
            (14, 101),
            (28, 81),
            (34, 99),
            (35, 32),
            (37, 0),
            (40, 10101),
        ]:
            raw = words()
            raw[i] = bad
            with self.subTest(i=i), self.assertRaises(ValueError):
                mcu.decode(raw)
        for raw in (words()[:-1], words() + [0], words(session=host.MASK)):
            with self.assertRaises(ValueError):
                mcu.decode(raw)
        self.assertEqual(mcu.decode(words())["session"], 0)
        raw = words()
        raw[40] += 1  # Still before the second take, a legal delay.
        self.assertEqual(mcu.decode(raw)["takes"][1].wait_us, 10081)

    def test_host_errors_and_release_bounds(self):
        for raw in (host_trace(3), host_trace()[:-1], host_trace() + b"\0"):
            with self.assertRaises(ValueError):
                host.decode(raw)

        def corrupt(index, **values):
            buf = bytearray(host_trace())
            offset = host.HEAD.size + index * host.ROW.size
            row = host.Event(*host.ROW.unpack_from(buf, offset))._replace(**values)
            host.ROW.pack_into(buf, offset, *row)
            return host.decode(buf)

        for field in (
            "ordinal",
            "kind",
            "epoch",
            "outcome",
            "unsafe",
            "source",
            "sample_us",
            "command",
            "point",
            "end",
            "gate",
        ):
            with self.subTest(field=field), self.assertRaises(ValueError):
                corrupt(3, **{field: 33})
        # The owner may have been preempted immediately after unlocking.
        self.assertEqual(corrupt(0, release_hi=20_000_000_000)[1].command, 21)

    def test_failed_and_nested(self):
        lock = threading.RLock()
        c = NS(trace_epoch=1, mode="shadow", arm_pending=False, lock=lock)
        for nested in (True, False):
            trace = host.Trace(lock)
            if nested:
                with lock, trace.visit(c, host.RX, 1):
                    pass
            else:
                with (
                    self.assertRaisesRegex(RuntimeError, "injected"),
                    trace.visit(c, host.RX, 1),
                ):
                    raise RuntimeError("injected")
            self.assertFalse(lock._is_owned())
            with self.assertRaises(ValueError):
                host.decode(trace.seal())

    def test_wrap_and_stable_read(self):
        raw = words(1)
        for i in [12, 13, 14, 15]:
            raw[i] = (raw[i] - 101) & host.MASK
        for offset in range(18, len(raw), 11):
            for i in (2, 3, 4, 8):
                if raw[offset + i]:
                    raw[offset + i] = (raw[offset + i] - 101) & host.MASK
        self.assertEqual(mcu.decode(raw)["takes"][0].adopted_us, 9)
        stream = iter(raw + raw)
        with self.assertRaisesRegex(ValueError, "different M2W1"):
            mcu.read_frozen(lambda _: next(stream), 17)
        stream = iter(raw + raw[:-1] + [9])
        with self.assertRaisesRegex(ValueError, "unstable M2C1"):
            mcu.read_frozen(lambda _: next(stream))


class BudgetTests(unittest.TestCase):
    def test_same_deadline_for_all_three_records(self):
        _, rt = sample()
        w = [0x4D325731, 96, 18, 192, 96, 96, 0, 0]
        for i in range(96):
            w.extend([3001 + i, 0x10101, 0, i, i] + [0] * 13)
        rt[11:23] = [0, 96, 96, 96, 0, 0, 0, 96, 0, 0, 0, 0]
        rt[78:82] = [0] * 4
        for i in range(4):
            rt[126 + 4 * i : 130 + 4 * i] = [3001 + i, 0x1010101, 0xFFFFFFFF, 0]
        board = rt + w + words(64)
        self.assertEqual(2 * len(board), 6208)
        lock = threading.Lock()
        c = NS(
            lock=lock,
            mode="shadow",
            arm_pending=False,
            feedback=NS(seq=183350, enabled=False),
            rx_time=0.0,
            stop_event=threading.Event(),
        )

        def run(duration):
            t = 0.0
            count = 0

            def read(route, index, timeout):
                nonlocal count, t
                self.assertFalse(lock.locked())
                self.assertEqual(route, "duck_m2_read")
                self.assertTrue(0 < timeout <= 0.2)
                count += 1
                t = c.rx_time = duration * count / 6208
                return board[index - 135]

            c.rx_time = 0.0
            c.bridge = NS(call=read)
            log = {}
            try:
                return window.collect_idle(c, lambda: t, trace=log, with_consume=True)
            finally:
                self.assertEqual(count, 6208)
                self.assertIsNone(log["checks"][-1]["index"])

        result = run(14.999999)
        self.assertEqual(len(result["consume"]["decoded"]["overwritten"]), 63)
        for t in (15, 15.000001):
            with self.assertRaises(TimeoutError):
                run(t)
