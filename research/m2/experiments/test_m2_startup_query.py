"""Compile both real handlers and the one-shot capture, with simulated peripherals."""

import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock

import m2_startup_reader as query
from test_m2_disarm_timing import BASE, LIB, PRE, PRELUDE

POST = r"""
#include "m2_page_trace.h"
int main(int argc,char**){
 std::vector<uint8_t> q(20),tag(16,0x58);
 assert(fread(q.data(),1,q.size(),stdin)==q.size());
 auto empty=[&](){assert(m2page::read(q)==m2page::Reply{});};
 empty();
 uint8_t pair[32];
 for(unsigned i=0;i<32;i++)pair[i]=i+argc-1;
 m2boot::publish(0,pair);
 bound=false;empty();bound=true;
 m2bus::fail=true;empty();m2bus::fail=false;
 q[0]++;empty();q[0]--;
 q.push_back(1);empty();q.pop_back();
 auto invalid=q;
 memset(invalid.data()+4,3,16);
 assert(m2page::read(invalid)==m2page::Reply{});
 busy=true;
 auto reply=m2page::read(q);
 assert(reply!=m2page::Reply{} && reply==m2page::read(q));
 busy=false;
 assert(!capture.closed);
 for(auto word:capture.words)assert(!word);
 assert(fwrite(reply.data(),1,192,stdout)==192 && fflush(stdout)==0);
 if(!fread(tag.data(),1,16,stdin))return 0;
 auto binding=bindCapture(tag);
 assert(capture.words[0]==m2capture::Magic);
 assert(reply==m2page::read(q));
 assert((bindCapture(tag)==std::array<uint8_t,100>{}));

 assert(fwrite(binding.data(),1,100,stdout)==100);
}
"""


def compile_probe(root, rx=False):
    post = POST
    if rx == "slot":
        import m2_slot_compact as build
        import m2_slot_profile as reader
        import m2_slot_fixture
        post = POST.rstrip()[:-1] + m2_slot_fixture.CPP + "}\n"
    elif rx == "first":
        import m2_first_budget as build
        import m2_first_reader as reader
    elif rx == "budget":
        import m2_cycle_budget as build
        import m2_budget_reader as reader
    elif rx:
        import m2_rx_cycle as build
        import m2_rx_reader as reader
    else:
        import m2_startup_query as build
        reader = query
    sketch = root / "sketch"
    stamp, _ = build.stage(BASE, sketch)
    if stamp.encode() != reader.STAMP:
        raise ValueError("query source changed")
    ino = (sketch / "sketch.ino").read_text()
    pre = (
        PRE[: PRE.index("namespace m2capture")]
        + '#include <array>\n#include "m2_capture_trace.h"\n'
        + PRE[PRE.index("namespace m2rt") : PRE.index("namespace m2window")]
        + '#include "m2_window_trace.h"\n#include "m2_link_observe.h"\n'
        + ('#include "m2_rx_cycle.h"\n' if rx else "")
        + PRE[PRE.index("namespace m2consume") : PRE.index("uint32_t readCapture")]
        + PRE[PRE.index("int commandMu;") :]
    )
    peripherals = PRELUDE.replace(
        "namespace m2capture { int rates(){return 1;} }", ""
    ).replace("} capture,costTrace,", "int refused=0;} costTrace,")
    cpp = root / "query.cpp"
    cpp.write_text(
        pre
        + peripherals
        + "static m2capture::Capture capture;\n"
        + ino[
            ino.index("static uint32_t bindOnce(") : ino.index(
                '#include "m2_page_trace.h"'
            )
        ]
        + post
    )
    exe = root / "query"
    subprocess.run(
        [
            os.getenv("CXX", "c++"),
            "-std=c++17",
            "-I",
            sketch,
            "-I",
            sketch / LIB,
            cpp,
            "-o",
            exe,
        ],
        check=True,
    )
    return exe


class StartupQuery(unittest.TestCase):
    @unittest.skipUnless(BASE.exists(), "requires pinned rt02")
    def test_read_before_binding(self):
        with tempfile.TemporaryDirectory() as tmp:
            exe = compile_probe(Path(tmp))
            bridge = Mock()

            def handler(method, request, *, timeout):
                self.assertEqual((method, timeout), ("duck_m2_page", 0.2))
                raw = subprocess.check_output([exe], input=request + b"X" * 16)
                self.assertEqual(
                    raw[192:], b"M2I2" + b"X" * 16 + query.STAMP + bytes(range(16))
                )
                return raw[:192]

            bridge.call.side_effect = handler
            startup, req, reply = query.read(bridge)
            self.assertEqual(startup, bytes(range(16)))
            bridge.call.assert_called_once()
            for i in (*range(84), *range(100, 192)):
                damaged = bytearray(reply)
                damaged[i] ^= 1
                with self.subTest(i=i), self.assertRaises(ValueError):
                    query.decode(req, bytes(damaged))
            for bad in (
                None,
                bytearray(reply),
                reply[:-1],
                reply + b"x",
                bytes(192),
                reply[:84] + bytes(108),
            ):
                with self.assertRaises(ValueError):
                    query.decode(req, bad)
            with self.assertRaises(ValueError):
                query.decode(b"M2Q1" + bytes(16), reply)

    @unittest.skipUnless(BASE.exists(), "requires pinned rt02")
    def test_threaded_owner(self):
        self.run_threaded(False)

    @unittest.skipUnless(BASE.exists(), "requires pinned rt02")
    def test_rx_threaded_owner(self):
        self.run_threaded(True)

    @unittest.skipUnless(BASE.exists(), "requires pinned rt02")
    def test_rx_threaded_loss(self):
        self.run_threaded(True, lost=True)

    @unittest.skipUnless(BASE.exists(), "requires pinned rt02")
    def test_budget_threaded_loss(self):
        self.run_threaded("budget", lost=True)

    @unittest.skipUnless(BASE.exists(), "requires pinned rt02")
    def test_budget_threaded_no_loss(self):
        self.run_threaded("budget")

    @unittest.skipUnless(BASE.exists(), "requires pinned rt02")
    def test_first_threaded_loss(self):
        self.run_threaded("first", lost=True)

    @unittest.skipUnless(BASE.exists(), "requires pinned rt02")
    def test_first_threaded_no_loss(self):
        self.run_threaded("first")

    @unittest.skipUnless(BASE.exists(), "requires pinned rt02")
    def test_first_changed_second_read(self):
        self.run_threaded("first", lost=True, failure="unstable J2")

    def run_threaded(self, rx, *, lost=False, failure=""):
        import sys

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            exe = compile_probe(root, rx)
            run = subprocess.run(
                [
                    sys.executable,
                    "-B",
                    "-c",
                    (
                        "import sys;sys.path.insert(0,sys.argv[1]);"
                        "from test_m2_startup_query import run_owner;run_owner(sys.argv[2],rx=sys.argv[3],lost=bool(int(sys.argv[4])),failure=sys.argv[5])"
                    ),
                    Path(__file__).resolve().parent,
                    exe, str(rx or ""), str(int(lost)), failure,
                ],
                check=False,
                timeout=20,
                capture_output=True,
                text=True,
            )
            self.assertEqual(run.returncode, 0, run.stderr)
            if failure:
                self.assertIn('"fault": "unstable J2"', run.stdout)
                self.assertNotIn('"receipt": true', run.stdout)
                return
            self.assertIn('"receipt": true', run.stdout)
            self.assertIn('"fault": "startup"', run.stdout)
            self.assertIn('"commands": [[21, 0]]', run.stdout)
            if lost:
                self.assertIn('"router": ["sent", "unknown", "sent", "sent"]', run.stdout)
                pages = {"first": 124, "budget": 122}.get(rx, 120)
                self.assertIn(f'"pages": {pages}', run.stdout)
            else:
                self.assertIn('"router": ["sent", "unknown"]', run.stdout)

    def test_do_not_replace_or_repeat(self):
        with tempfile.TemporaryDirectory() as tmp:
            dest = Path(tmp) / "preflight"
            bridge = Mock()
            bridge.call.return_value = bytes(192)
            with self.assertRaises(ValueError):
                query.record(bridge, dest)
            self.assertFalse(dest.exists())
            dest.write_bytes(b"original")
            with self.assertRaises(FileExistsError):
                query.record(bridge, dest)
            self.assertEqual(dest.read_bytes(), b"original")
            bridge.call.assert_called_once()

    def test_no_retry(self):
        bridge = Mock()
        bridge.call.side_effect = TimeoutError
        with self.assertRaises(TimeoutError):
            query.read(bridge)
        bridge.call.assert_called_once()


def check_mixups(args, kw, digest, folder, reader=query, lost=False):
    import json
    import shutil
    import zipfile

    import m2_capture_reader as capture
    import m2_router_archive as archive

    path, sidecar, tag, boot = args
    original = (folder / "preflight.bin").read_bytes()
    test = unittest.TestCase()
    test.assertEqual(kw["preflight"], original)
    for src in (path, sidecar):
        shutil.copyfile(src, folder / src.name)
    (folder / "external.json").write_text(
        json.dumps(
            {
                "tag": tag,
                "boot": boot,
                "before": kw["before"],
                "digest": digest,
                "startup": kw["startup"].hex(),
            }
        )
    )
    # A different valid challenge/echo pair, but the exact same startup.
    other = bytearray(original)
    other[4] ^= 1
    other[24] ^= 1
    other = bytes(other)
    test.assertEqual(reader.identify(other), kw["startup"])
    mixed = kw | {"preflight": other}
    with test.assertRaisesRegex(ValueError, "different external preflight"):
        archive.review(*args, **mixed, digest=digest)
    bridge = Mock()
    with test.assertRaisesRegex(ValueError, "different external preflight"):
        archive.collect(bridge, path, folder / "wrong.router", tag, boot, **mixed)
    bridge.call.assert_not_called()
    test.assertFalse((folder / "wrong.router").exists())
    with test.assertRaises(ValueError):
        archive.review(*args, **(kw | {"preflight": None}), digest=digest)
    with zipfile.ZipFile(path) as z:
        host = z.read("host.bin")
        receipt = json.loads(z.read("receipt.json"))
    value = bytes.fromhex(receipt["preflight"])
    test.assertEqual(value[:212], original)
    for altered in (other + value[212:], value[:-1] + bytes([value[-1] ^ 1])):
        body = receipt.copy()
        body.pop("bundle_sha256")
        body["preflight"] = altered.hex()
        body["bundle_sha256"] = capture._digest(body)
        with test.assertRaisesRegex(ValueError, "different preflight trial"):
            capture.review_voltage(body, host, segment_links=(7, 8))
    result = archive.review(*args, **kw, digest=digest)
    test.assertEqual(result["preflight"], original.hex())
    test.assertEqual("rx" in result, reader is not query)
    if reader is not query:
        if lost:
            report = result["rx"]
            test.assertEqual((report["status"], report["seq"]), ("covered", 5001))
            test.assertEqual(report["check_to_send_us"], 95)
            first, retry = report["attempts"]
            test.assertEqual([a["writable"] for a in (first, retry)], [0, 256])
            test.assertEqual(retry["advanced_segments"], 1)
            test.assertEqual([a["ack_vs_rx_sample"] for a in (first, retry)], ["before", "after"])
            test.assertEqual([a["required_bytes"] for a in (first, retry)], [262, 262])
        else:
            test.assertEqual(result["rx"]["status"], "no_refusal")
        test.assertFalse(result["rx"]["hardware_clearance"])
        with test.assertRaises(ValueError):
            query.identify(original)
        budget = reader.STAMP == capture.readout.stage_source("budget")
        j2 = receipt.get("slot_drain") is not None or reader.STAMP == capture.readout.stage_source("first")
        test.assertEqual("budget" in result, budget or j2)
        test.assertEqual("first_budget" in receipt, j2)

        def reject_page(key, variants):
            for changed in variants:
                body = receipt.copy()
                body.pop("bundle_sha256")
                if changed is None:
                    body.pop(key)
                else:
                    body[key] = changed
                body["bundle_sha256"] = capture._digest(body)
                with test.assertRaises(ValueError):
                    capture.review_voltage(body, host, segment_links=(7, 8))

        if j2:
            report = result["budget"]
            test.assertFalse(report["hardware_clearance"])
            test.assertEqual(report["ticks"], 2004)
            test.assertEqual(report["rows"]["longest_tail"]["seq"], 5000)
            match = report["first_refusal"]
            page = receipt["first_budget"]
            reject_page("first_budget", (None, page[:-1], page + [0]))
            reject_page("budget", (None, receipt["budget"][:-1]))
            for index in (0, 1, 2, 4, 5, 6, 10, 12, 13, 14, 15):
                bad = page.copy()
                # C3's early incident froze before 5001. At voltage-only
                # review move start past read. The full archive also checks
                # a one-us shift against the independent C3 pick.
                bad[index] ^= 4 if index == 12 and "slot_drain" in receipt else 1
                reject_page("first_budget", [bad])
            if lost:
                test.assertEqual(report["cross_checked_ticks"], [3000, 5000, 5001])
                test.assertEqual(report["refusal_tick"]["seq"], 5001)
                test.assertEqual(match, dict(
                    seq=5001, status="same_tick", extrema=[], ring="retained",
                    slack_us=9975, attempt_minus_ready_us=5, return_minus_deadline_us=-8342,
                ))
            else:
                test.assertNotIn("refusal_tick", report)
                test.assertEqual(match, dict(seq=None, status="no_refusal", ring="no_refusal"))

        if budget:
            test.assertEqual(result["budget"]["ticks"], 2004)
            test.assertFalse(result["budget"]["hardware_clearance"])
            match = result["budget"]["first_refusal"]
            test.assertEqual(result["budget"]["cross_checked_ticks"], [3000, 5001])
            if lost:
                test.assertEqual(match, dict(
                    seq=5001, status="same_tick", extrema=["longest_tail"],
                    slack_us=9975, attempt_minus_ready_us=5, return_minus_deadline_us=-8342,
                ))
            else:
                test.assertEqual(match, dict(seq=None, status="no_refusal"))
            words = receipt["budget"]
            # A preceding extreme has valid times but tells us nothing about 5001.
            moved = words.copy()
            moved[20:30] = [5000] + [x-10000 for x in words[21:30]]
            body = receipt.copy()
            body.pop("bundle_sha256")
            body["budget"] = moved
            body["bundle_sha256"] = capture._digest(body)
            other = capture.review_voltage(body, host, segment_links=(7, 8))["budget"]
            if lost:
                test.assertEqual(other["first_refusal"], dict(seq=5001, status="not_retained"))
            # Each page remains valid in isolation. The cross-page clocks disagree.
            for positions in ((12, 32), (18, 38), (19, 39), (23,), (24,), (25,)):
                altered = words.copy()
                for pos in positions:
                    altered[pos] += 1
                reader.decode(altered, bytes.fromhex(receipt["binding_reply"])[84:], 5003)
                reject_page("budget", [altered])
            reject_page("budget", (None, words[:-1], words[:2]+[2003]+words[3:],
                                   words[:6]+[words[6]^1]+words[7:]))
        reject_page("rx", (None, receipt["rx"][:-1], receipt["rx"][:-1]+[1]))


def append_rx_loss(board):
    """Follow a recovered report with a 262 B loss despite one more ACK."""
    b, w = board.bound, board.counters
    begin = 20010100
    gate = 4202 - 3239
    b[gate + 3] += 1
    b[gate + 46:gate + 48] = [200, 518]
    b[gate + 52:gate + 63] = [
        5001, 0x30200, begin, begin + 600, 1650, 0, 769, 7, 8, 25, 25
    ]
    b[9] += 1
    b[5346 - 3239 + 1] += 1
    w.update(enumerate([5, 4, 5], 277 + 3))
    first = 277 + 8 + 3 * 18
    w[first + 7] = 262 << 16
    w.update(enumerate([
        5001, 0x30200, 0, begin + 1500, begin + 1628, 0, begin + 1564,
        (262 << 16) | 256, (4 << 16) | 256, 0x03040303,
        49, 904, 22, 904, 2, 874, 0, 31,
    ], first + 18))
    w[135 + 15] += 1
    for offset in (82, 126):
        w.update(enumerate([5001, 0x3030200, 256 << 16, (1660 << 16) | 262], 135 + offset))
    ref = 5306 - 3239
    b.extend([0x4D325831, *b[ref + 1:ref + 10]])
    for i in range(3):
        t = 20000000 + 10000 * i
        b.extend([t + 10, (100, 109, 118)[i], 3, t - 2, t - 1, t, 50 + i * 16, t, 0, 0])


def run_owner(exe, folder=None, rx=False, *, lost=False, compact=None, failure="", slot_fault="", framework=None):
    if rx == "slot":
        import m2_slot_profile as reader
        import m2_slot_fixture
        decode = reader.decode_startup
    elif rx == "first":
        import m2_first_reader as reader
        decode = reader.decode_startup
    elif rx == "budget":
        import m2_budget_reader as reader
        decode = reader.decode_startup
    elif rx:
        import m2_rx_reader as reader
        decode = reader.decode_startup
    else:
        reader = query
        decode = query.decode
    from contextlib import ExitStack

    import m2_shadow_load as shadow
    from verify_m2_owner import exercise

    with ExitStack() as stack:
        inline = compact is not None and compact.inline
        lib = shadow.runtime(stack, BASE.parent, owner=True, compact=inline)
        worker = stack.enter_context(
            subprocess.Popen([exe], stdin=subprocess.PIPE, stdout=subprocess.PIPE)
        )

        class Probe:
            def call(self, method, request, *, timeout):
                if (method, timeout) != ("duck_m2_page", 0.2):
                    raise ValueError("unexpected method")
                worker.stdin.write(request)
                worker.stdin.flush()
                return worker.stdout.read(192)

            def bind(self, tag):
                worker.stdin.write(tag)
                worker.stdin.flush()
                response = worker.stdout.read(100)
                if rx == "slot":
                    self.slot_words = m2_slot_fixture.receive(worker)
                if compact is not None and compact.tag is None:
                    compact.bind(tag, response, self.original)
                return response

            def review(self, args, kw, digest):
                check_mixups(args, kw, digest, folder, reader, lost)

        probe = Probe()
        probe.lost = lost
        probe.slot_fault = slot_fault
        probe.append_rx_loss = append_rx_loss
        probe.mode = rx if rx in ("first", "budget", "slot") else "rx" if rx else "query"
        if folder is None:
            folder = Path(stack.enter_context(tempfile.TemporaryDirectory()))
        original = folder / "preflight.bin"
        probe.startup, probe.original = reader.record(probe, original)
        request, reply = probe.original[:20], probe.original[20:]
        if compact is None or inline:
            exercise(lib, failure, framework, link=True, boot_probe=probe, compact=compact)
        else:
            with compact.instrument(lib):
                exercise(lib, "", framework, link=True, boot_probe=probe)
        if worker.wait(timeout=1):
            raise ValueError("probe failed")

        if failure:
            return

        # A new boot of the same image answers the original challenge with
        # another startup value. Preserve the first observation for Trial.
        worker = stack.enter_context(
            subprocess.Popen(
                [exe, "new-boot"], stdin=subprocess.PIPE, stdout=subprocess.PIPE
            )
        )
        changed = probe.call("duck_m2_page", request, timeout=0.2)
        if decode(request, changed) == decode(request, reply):
            raise ValueError("startup did not change")
        exercise(lib, "startup", framework, link=True, boot_probe=probe)
        if worker.wait(timeout=1):
            raise ValueError("replacement probe failed")
        if original.read_bytes() != probe.original:
            raise ValueError("changed original after restart")
