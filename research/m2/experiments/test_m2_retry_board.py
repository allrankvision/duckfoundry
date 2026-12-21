import os
import subprocess
import tempfile
import unittest
import uuid
from pathlib import Path

import m2_page_reader as pages
import m2_retry_board as board
import m2_retry_board_reader as reader
import m2_terminal_reader as terminal
import verify_m2_window as window
from test_m2_retry_trace import ARCHIVE
from test_m2_terminal_trace import ARGS, PRE, TAG

BOOT = bytes(range(1, 17))


@unittest.skipUnless(ARCHIVE.exists(), "requires rt02")
class Board(unittest.TestCase):
    def test_equivalence(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            sketch = root / "window"
            window.stage(ARCHIVE, sketch)
            ref = window.build(sketch, root / "reference", True)
            board.patch_link(sketch)
            exe = window.build(sketch, root / "candidate", True, board_gates=True)
            for case in window.CASES:
                with self.subTest(case=case):
                    actual = window.read_run(exe, case)
                    self.assertEqual(actual[:3], window.read_run(ref, case))
                    _, rt, raw, words = actual
                    if case in ("overflow", "mismatch", "powered_flag"):
                        with self.assertRaises(ValueError):
                            reader.decode(words, raw, rt, startup=BOOT)
                        continue
                    rows = reader.decode(words, raw, rt, startup=BOOT)
                    if case == "recovery":
                        self.assertEqual(rows[-1]["outcome"], "success")
                        self.assertEqual(
                            [a["ack_processed_us"] for a in rows], [None, 28000]
                        )
                        self.assertEqual(
                            [a["snapshot"]["writable"] for a in rows], [0, 1024]
                        )
                        self.assertEqual(rows[-1]["snapshot"]["acknowledged"], 4)
                        for wrong in [26999, 29001]:
                            changed = words.copy()
                            changed[reader.HEADER + reader.WIDTH + 3] = wrong
                            with self.assertRaises(ValueError):
                                reader.decode(changed, raw, rt, startup=BOOT)
                    if case == "main_3399":
                        self.assertEqual(rows[0]["outcome"], "again")
                        self.assertEqual(rows[0]["post_us"], 3399)
                    if case in ("newer", "link_down"):
                        self.assertIsNone(rows[0]["post_us"])
                    if case == "main_3400":
                        self.assertEqual(rows[0]["post_us"], 3400)
                        self.assertEqual(rows[0]["outcome"], "budget")
                    if case in ("capacity", "main_3400"):
                        memory = {135: rt, 277: raw, 4202: words}
                        tag = uuid.uuid4()

                        def reply(start, request, memory=memory):
                            count = pages.HEADER.unpack(request)[-1]
                            base = max(k for k in memory if k <= start)
                            values = memory[base][start - base : start - base + count]
                            return request + pages.BODY.pack(
                                *(values + [0] * (40 - count))
                            )

                        span = pages.Pages(tag, reply)
                        binding = b"M2I2" + tag.bytes + reader.STAMP + BOOT
                        self.assertEqual(
                            reader.read_frozen(span, binding=binding, startup=BOOT),
                            rows,
                        )
                        for bad in [
                            binding[:-1] + b"X",
                            binding[:20] + bytes(64) + BOOT,
                        ]:
                            with self.assertRaises(ValueError):
                                reader.read_frozen(span, binding=bad, startup=BOOT)
                        for pos in (0, 3, 4, 8, 9, 10, 11, 12, 13, 14):
                            changed = words.copy()
                            changed[pos] ^= 1 << 31
                            with self.subTest(word=pos), self.assertRaises(ValueError):
                                reader.decode(changed, raw, rt, startup=BOOT)

    def test_frozen_page(self):
        self.check_page(board, reader, False)

    def test_segment_frozen_page(self):
        import m2_segment_board
        import m2_segment_reader

        self.check_page(m2_segment_board, m2_segment_reader, True)

    def check_page(self, variant, decoder, segments):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            sketch = root / "sketch"
            source, _ = variant.stage(ARCHIVE, sketch)
            self.assertEqual(source.encode(), decoder.STAMP)
            ino = (sketch / "sketch.ino").read_text()
            pre = (
                PRE[: PRE.index("namespace m2window")]
                + '#include "m2_window_trace.h"\n'
                + PRE[PRE.index("namespace m2consume") :]
            )
            pre = (
                pre[: pre.index("uint32_t readCapture")]
                + pre[pre.index("int commandMu;") :]
            )
            test = root / "check.cpp"
            test.write_text(
                pre
                + r"""
#include "m2_terminal_boot.h"
namespace m2capture { int rates(){return 1;} }
namespace m2bus {bool fail=false;bool failed(){return fail;}}
namespace m2link {constexpr unsigned LastSeq=0;}
struct Fake {
 unsigned m[1]{};
 unsigned read(unsigned i,int=0,int=0,int=0) {
    if(!i)return m2capture::Magic;
    if(i<=4)return 0x58585858;
    return i==8?2999:0;
 }
} capture,costTrace,voltageTrace,incident,linkProbe;
int linkFrozen=0,detailFrozen=0;
uint32_t micros(){return 0;}
uint32_t readLocalResult(unsigned){return 0;}
m2window::Log windowLog;
"""
                + ino[
                    ino.index('#include "m2_retry_board.h"') : ino.index(
                        '#include "m2_page_trace.h"'
                    )
                ]
                + r"""
#include "m2_page_trace.h"
int main(){
 std::vector<uint8_t> r(32);
 assert(fread(r.data(),1,32,stdin)==32);
 for(int i=0;i<16;i++)m2boot::id[i]=i+1;
 auto empty=[&](){assert(m2page::read(r)==m2page::Reply{});};
 empty();linkFrozen=1;empty();detailFrozen=1;
 auto good=m2page::read(r);
 assert(m2page::get(good.data()+32)==m2gates::Magic);
 assert(!memcmp(good.data()+48,m2boot::id,16));
 bound=false;empty();bound=true;
 m2bus::fail=true;empty();m2bus::fail=false;
 r[28]++;empty();r[28]--;
 r[4]++;empty();r[4]--;
 windowLog.words[5]=1;empty();windowLog.words[5]=0;
 windowLog.words[6]=1;empty();windowLog.words[6]=0;
 m2boot::ready=1;
 terminalTrace.receive(0,0,8,2,100);
 assert(terminalTrace.select(0,0,100,5005,120,1));
 terminalTrace.adopted(123);
 assert(fread(r.data(),1,32,stdin)==32);
 auto stop=m2page::read(r);
 assert(fwrite(stop.data(),1,stop.size(),stdout)==stop.size());
}
"""
            )
            exe = root / "check"
            subprocess.run(
                [
                    os.getenv("CXX", "c++"),
                    "-std=c++17",
                    "-I",
                    sketch,
                    "-I",
                    sketch / board.LIB,
                    test,
                    "-o",
                    exe,
                ],
                check=True,
            )
            data = subprocess.check_output(
                [exe],
                input=pages.HEADER.pack(b"M2P1", TAG, 1, decoder.OFFSET, decoder.HEADER)
                + pages.HEADER.pack(b"M2P1", TAG, 105, 4186, 16),
            )
            args = ARGS | {
                "binding": b"M2I2" + TAG + decoder.STAMP + BOOT,
                "startup": BOOT,
            }
            with self.assertRaises(ValueError):
                terminal.review(data, **args)
            result = terminal.review(
                data, retry_board=not segments, segment_board=segments, **args
            )
            self.assertTrue(result["adopted"])
            self.assertEqual(result["rx_to_adoption_us"], 23)
            self.assertFalse(result["hardware_clearance"])
            for stamp in (terminal.BOOT_STAMP, bytes(64)):
                with self.assertRaises(ValueError):
                    terminal.review(
                        data,
                        retry_board=not segments,
                        segment_board=segments,
                        **(args | {"binding": b"M2I2" + TAG + stamp + BOOT}),
                    )
