"""Private, threaded C3 owner rehearsal with compiled binding and simulated I/O."""
import copy
import io
import json
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import threading
import unittest
import zipfile
from unittest.mock import patch

from test_m2_readout import msgpack

import m2_capture_reader as capture
import m2_slot_drain as drain
from test_m2_startup_query import compile_probe

CHILD = """
import sys
from pathlib import Path
sys.path.insert(0, sys.argv[1])
from test_m2_startup_query import run_owner
run_owner(sys.argv[2], Path(sys.argv[3]), 'slot',
          lost=sys.argv[4]!='normal', slot_fault=sys.argv[4])
"""


class SlotOwner(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        temp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(temp.cleanup)
        cls.root = Path(temp.name)
        cls.exe = compile_probe(cls.root, "slot")
        cls.results = {}

    def exercise(self, mode):
        if mode not in self.results:
            # A failed subtest can leave a partial receipt. Keep it isolated
            # when another assertion requests the same simulated mode.
            path = Path(tempfile.mkdtemp(prefix=mode + "-", dir=self.root))
            child = subprocess.run(
                [sys.executable, "-B", "-c", CHILD, str(Path(__file__).resolve().parent),
                 str(self.exe), str(path), mode], capture_output=True, text=True, timeout=30)
            self.assertEqual(child.returncode, 0, child.stderr[-2000:])
            trial, restart = map(json.loads, child.stdout.splitlines())
            self.assertTrue(trial["receipt"])
            self.assertEqual(trial["calls"].count("terminal"), 1)
            self.assertEqual(trial["calls"][-1], "disconnect")
            self.assertEqual([c for c, _ in trial["commands"]], list(range(21, 28)))
            self.assertEqual(trial["commands"][-1], [27, 0])
            self.assertEqual((restart["fault"], restart["pages"], restart["receipt"]),
                             ("startup", 0, False))
            with zipfile.ZipFile(path / "receipt.zip") as archive:
                host = archive.read("host.bin")
                body = json.loads(archive.read("receipt.json"))
            ext = json.loads((path / "external.json").read_text())
            pre = (path / "preflight.bin").read_bytes()
            self.results[mode] = (body, host, ext, pre, trial["pages"])
        return self.results[mode]

    def review(self, mode, change=None, variant="slot"):
        body, host, ext, pre, pages = self.exercise(mode)
        if change:
            body = copy.deepcopy(body)
            change(body)
            del body["bundle_sha256"]
            body["bundle_sha256"] = capture._digest(body)
        saved = io.BytesIO()
        with zipfile.ZipFile(saved, "w") as archive:
            archive.writestr("host.bin", host)
            archive.writestr("receipt.json", json.dumps(body))
        return capture.review_stopped(
            saved, ext["tag"], ext["boot"], segment_links=(7, 8),
            startup=capture.readout.startup_query("slot").identify(pre),
            with_stages=variant, preflight=pre, require_observation=True)

    def test_incomplete_attempt_does_not_mask_the_next_failure(self):
        result = subprocess.CompletedProcess([], 1, "", "stale feedback")
        with patch.object(subprocess, "run", return_value=result) as invoke:
            for _ in range(2):
                with self.assertRaisesRegex(AssertionError, "stale feedback"):
                    self.exercise("partial")
            first, second = [Path(c.args[0][-2]) for c in invoke.call_args_list]
        self.assertNotEqual(first, second)
        self.assertTrue(first.is_dir() and second.is_dir())
        self.assertNotIn("partial", self.results)

    def test_separate_refusal_and_overwrite(self):
        for mode in ("normal", "loss"):
            lost = mode == "loss"
            report = self.review(mode)
            self.assertEqual(self.exercise(mode)[-1], 120 if lost else 117)
            self.assertEqual(report["budget"]["first_refusal"]["seq"], 5001 if lost else None)
            slot = report["slot_drain"]
            self.assertEqual((slot["status"], slot["pages"]), ("collected", 17))
            detail = slot["detail"]
            self.assertEqual(detail["incident_overlap"], [])
            self.assertEqual(detail["budget_overlap"], [5000, 5001] if lost else [5000])
            jump, = detail["jumps"]
            self.assertEqual((jump["tick"], jump["skipped"], jump["selected"], jump["finding"]),
                             (5003, 24, 25, "overwritten_in_jump_batch"))
            self.assertFalse(slot["hardware_clearance"])
            self.assertFalse(report["terminal_observation"]["physical_release_verified"])

    def test_optional_read_failure_preserves_terminal(self):
        for mode, pages in (("changed", 16), ("generation", 17), ("overflow", 16)):
            with self.subTest(mode=mode):
                report = self.review(mode)
                self.assertTrue(report["terminal_observation"]["adopted"])
                slot = report["slot_drain"]
                self.assertEqual((slot["status"], slot["pages"]), ("incomplete", pages))
                self.assertNotIn("detail", slot)
                self.assertNotIn("words", self.exercise(mode)[0]["slot_drain"])
                self.assertEqual(self.exercise(mode)[-1], 103 + pages)
        with self.assertRaises(ValueError):
            self.review("changed", lambda m: m["slot_drain"].update(words=[]))
        with self.assertRaises(ValueError):
            self.review("generation", lambda m: m["slot_drain"]["requests"][-1].__setitem__(1, 1))

    def test_no_extra_request_on_ambiguous_terminal(self):
        for mode, status in (("empty", "no_snapshot"), ("later", "no_unambiguous_adoption")):
            slot = self.review(mode)["slot_drain"]
            self.assertEqual((slot["status"], slot["pages"]), (status, 0))
            self.assertEqual(self.exercise(mode)[-1], 103)

    def test_full_review_checks_late_tick_even_when_early_ring_froze(self):
        def shift(body):
            body["first_budget"][12] += 1
        with self.assertRaisesRegex(ValueError, "slot budget tick"):
            self.review("loss", shift)

    def test_reject_mixed_even_with_new_digest(self):
        with self.assertRaises(ValueError):
            self.review("loss", variant="first")
        for key in ("terminal_observation", "slot_drain", "first_budget"):
            with self.assertRaises(ValueError):
                self.review("loss", lambda m: m.pop(key))
        for change in (
            lambda d: d["requests"][1].__setitem__(0, 3),
            lambda d: d["requests"][-1].__setitem__(3, 0),
            lambda d: d["marker"].__setitem__(5, 3),
            lambda d: d["words"].__setitem__(12, 3),
            lambda d: d["words"].__setitem__(-6, 42),
            lambda d: d["words"].pop(),
            lambda d: d.update(elapsed_ns=drain.BUDGET_NS),
            lambda d: d.update(physical_release_verified=True),
            lambda d: d.update(hardware_clearance=True),
            lambda d: d.update(terminal_ns=0),
            lambda d: d.update(terminal=""),
            lambda d: d.pop("observation"),
        ):
            with self.assertRaises(ValueError):
                self.review("loss", lambda m: change(m["slot_drain"]))

    @patch.dict(sys.modules, {"msgpack": msgpack})
    def test_replaced_stream_is_not_consumed(self):
        rpc = capture.readout.Readout(
            "", threading.Event(), threading.RLock(), with_incident=True, with_voltage=True,
            with_timing=True, with_segments=True, with_stages="slot")
        rpc.tag, rpc.seq = bytes(range(16)), 70
        original, rpc.stream = socket.socketpair()
        self.addCleanup(original.close)
        self.addCleanup(rpc.stream.close)
        with self.assertRaisesRegex(ValueError, "wrong C3 stream"):
            drain.drain_bound(rpc, original, stop_return_ns=1, binding=b"M2I2"+rpc.tag,
                              preflight=None, nonce=None, session=0, reconnects=0,
                              command=27, final=5003, ordinal=70)
        self.assertTrue(rpc.closed)
        self.assertEqual((original.fileno(), rpc.stream.fileno()), (-1, -1))
