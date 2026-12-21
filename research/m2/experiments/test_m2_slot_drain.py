"""Local MessagePack route with a virtual per-page cost on one monotonic clock."""
import hashlib
import socket
import sys
import struct
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

from test_m2_readout import msgpack

import m2_slot_drain as drain
import m2_slot_reader as slots
from m2_page_reader import HEADER, BODY, SIZE
from test_m2_slot_window import BOOT, build, fixture, paired_incident


def identity(ordinal=121, compact=False):
    stamp = slots.COMPACT_STAMP if compact else slots.STAMP
    req = b"M2Q1"+bytes(range(16))
    raw = req*2+stamp+BOOT+bytes(92)
    nonce = bytes(range(16))
    tag = hashlib.sha256(b"M2Q1-trial"+raw+nonce).digest()[:16]
    binding = b"M2I2"+tag+stamp+BOOT
    return dict(binding=binding, preflight=raw, nonce=nonce, session=8, reconnects=2,
                command=2681, final=183000, ordinal=ordinal, compact=compact)


@patch.dict(sys.modules, {"msgpack": msgpack})
def exercise(words, *, fault="", ordinal=121, cost=1_000_000, first=None):
    compact = words[0] == slots.COMPACT_MAGIC
    base = slots.COMPACT_OFFSET if compact else slots.OFFSET
    args = identity(ordinal, compact)
    tag = args["binding"][4:20]
    marker = [0x4D324231, *struct.unpack("<4I", tag), 8, 2, 0, 2999, 123,
              1000000, 1000000, 0, 0]
    flags = {"received": 1, "selected": 3, "later": 23, "repeat": 55}.get(fault, 7)
    terminal = [0x4D325A32, flags, 2681, 8, 2, 0xfffffff0,
                183352 if flags & 2 else 0, 5 if flags & 2 else 0, int(bool(flags & 2)),
                20 if flags & 4 else 0, 16, 0, *struct.unpack("<4I", BOOT)]
    if fault == "wrong_stop":
        terminal[2] += 1
    local, remote = socket.socketpair()
    stopped = threading.Event()
    if fault != "not_stopped":
        stopped.set()
    start = 100_000_000
    now = [start]
    seen, errors = [], []

    def serve():
        try:
            with remote:
                remote.settimeout(1)
                unpacker = msgpack.Unpacker(raw=False)
                while True:
                    b = remote.recv(256)
                    if not b:
                        return
                    unpacker.feed(b)
                    for op, rpc_id, method, (request,) in unpacker:
                        magic, trial, seq, offset, n = HEADER.unpack(request)
                        if (op, method, magic, trial, seq, rpc_id) != (
                                0, "duck_m2_page", b"M2P1", tag, ordinal+len(seen), seq+1):
                            raise ValueError("unknown traffic")
                        seen.append(offset)
                        if len(seen) == 1:
                            if (offset, n) != (4186, 16):
                                raise ValueError("wrong first request")
                            data = terminal
                        elif offset == 3239 and n == 14:
                            data = marker.copy()
                            if fault == "generation" and len(seen) > 2:
                                data[7] += 1
                        elif base <= offset < base+len(words):
                            j = offset-base
                            data = words[j:j+n]
                            if fault == "changed" and not j and n == 40:
                                data[6] += 1
                        else:
                            raise ValueError("non-diagnostic page")
                        if len(data) != n:
                            raise ValueError("bad span length")
                        if fault == "disconnect" and len(seen) == 4:
                            return
                        value = request+BODY.pack(*data, *([0]*(40-n)))
                        if fault == "empty" and len(seen) == 1:
                            value = bytes(SIZE)
                        if fault == "reordered" and len(seen) == 3:
                            rpc_id -= 1
                        now[0] += first if len(seen) == 1 and first is not None else cost
                        remote.sendall(msgpack.packb([1, rpc_id, None, value], use_bin_type=True))
        except (ConnectionResetError, BrokenPipeError):
            pass
        except Exception as exc:
            errors.append(exc)

    thread = threading.Thread(target=serve)
    thread.start()
    try:
        record = drain.drain(local, stopped, stop_return_ns=start, clock=lambda: now[0], **args)
    finally:
        thread.join(2)
        if thread.is_alive() or local.fileno() != -1 or remote.fileno() != -1:
            raise RuntimeError("unfinished cleanup")
        if errors:
            raise errors[0]
    if seen != [row[1] for row in record["requests"]]:
        raise ValueError("request count")
    return record


class Drain(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with tempfile.TemporaryDirectory() as tmp:
            cls.words, cls.raw = fixture(build(Path(tmp)), 0)

    def test_success_and_order(self):
        for ordinal in (121, 124):
            r = exercise(self.words, ordinal=ordinal)
            self.assertEqual(len(r["requests"]), 28)
            self.assertEqual(r["requests"][0], (ordinal, 4186, 16, 0))
            self.assertEqual(r["terminal_ns"], 1_000_000)
            report = drain.review(r, self.raw, incident=paired_incident(), **identity(ordinal))
            self.assertEqual(report["jumps"][0]["finding"], "overwritten_in_jump_batch")
            self.assertFalse(report["hardware_clearance"])

    def test_stop_has_priority(self):
        for fault in ("empty", "received", "selected", "later", "repeat"):
            r = exercise(self.words, fault=fault)
            self.assertEqual(len(r["requests"]), 1)
            self.assertNotIn("words", r)
            with self.assertRaises(ValueError):
                drain.review(r, self.raw, **identity())
        for fault in ("wrong_stop", "not_stopped"):
            with self.assertRaises(ValueError):
                exercise(self.words, fault=fault)

    def test_same_deadline(self):
        for first in (0, 100_000_000, 173_000_000):
            cost = (drain.BUDGET_NS-first-1)//27
            r = exercise(self.words, first=first, cost=cost)
            self.assertEqual(r["status"], "collected")
            above = exercise(self.words, first=first, cost=cost+1)
            self.assertEqual(above["status"], "incomplete")
            self.assertEqual(above["terminal"], r["terminal"])
            self.assertEqual(above["error"], "TimeoutError")
            self.assertNotIn("words", above)
        with self.assertRaises(TimeoutError):
            exercise(self.words, first=drain.BUDGET_NS)

    def test_discard_partial(self):
        ref = exercise(self.words)
        for fault in ("disconnect", "changed", "generation", "reordered"):
            r = exercise(self.words, fault=fault)
            self.assertEqual(r["status"], "incomplete")
            self.assertEqual(r["terminal"], ref["terminal"])
            self.assertNotIn("words", r)
            with self.assertRaises(ValueError):
                drain.review(r, self.raw, **identity())

    def test_replay_tamper(self):
        for kind in ("order", "time", "command", "page"):
            r = exercise(self.words)
            if kind == "order":
                r["requests"].pop()
            elif kind == "time":
                r["elapsed_ns"] = drain.BUDGET_NS
            elif kind == "command":
                r["observation"]["adopted"] = False
            else:
                r["words"][0] ^= 1
            with self.assertRaises(ValueError):
                drain.review(r, self.raw, **identity())


class Compact(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        for compact in (False, True):
            tmp = tempfile.TemporaryDirectory()
            cls.addClassCleanup(tmp.cleanup)
            exe = build(Path(tmp.name), compact=compact)
            if compact:
                cls.small = exe
            else:
                cls.full = exe

    def test_lossless_across_boundaries(self):
        for jump in (3064, 5955, 157155, 182998, 183000):
            for mode in range(9):
                with self.subTest(jump=jump, mode=mode):
                    before, _ = fixture(self.full, mode, jump)
                    after, _ = fixture(self.small, mode, jump)
                    self.assertEqual(slots.expand(after), before)

    def test_budget_and_identity(self):
        w, raw = fixture(self.small, 0)
        r = exercise(w, first=5_000_000, cost=10_000_000)
        self.assertEqual((len(r["requests"]), r["elapsed_ns"]), (18, 175_000_000))
        result = drain.review(r, raw, **identity(compact=True))
        self.assertEqual(result["trigger"], 5955)
        with self.assertRaises(ValueError):
            drain.review(r, raw, **identity())
        self.assertEqual(exercise(w, fault="changed")["status"], "incomplete")
        self.assertEqual(exercise(w, cost=12_000_000)["status"], "incomplete")

    def test_overflow_preserves_terminal(self):
        w, raw = fixture(self.small, 0)
        w[slots.HEADER] = slots.MASK
        with self.assertRaises(ValueError):
            slots.expand(w)
        r = exercise(w)
        self.assertEqual(r["status"], "incomplete")
        self.assertTrue(r["observation"]["adopted"])
        self.assertNotIn("words", r)
