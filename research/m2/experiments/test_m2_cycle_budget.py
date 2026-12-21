"""Exercise the generated UNO Q page handler against a synthetic tick stream."""
import struct
import subprocess
import tempfile
import unittest
from pathlib import Path

import m2_budget_reader as reader
from m2_cycle_budget import stage
from test_m2_disarm_timing import BASE, BOOT, HEADER, LIB, PRE, PRELUDE, TAG

POST = r"""
#include "m2_page_trace.h"
int main(){
 std::vector<uint8_t> r(32);
 assert(fread(r.data(),1,32,stdin)==32);
 for(int i=0;i<16;i++)m2boot::id[i]=i+1;
 auto empty=[&](){assert(m2page::read(r)==m2page::Reply{});};
 linkFrozen=detailFrozen=m2boot::ready=1;
 linkProbe.m[0]=183000;
 constexpr unsigned TICK_US=10000;
 uint32_t deadline=0xfffffff0u-TICK_US,overruns=0;
 m2budget::Row budget{};
 bool budgetFinal=false;
 struct {unsigned seq,deadline,stats,finish,ready;} cost{},pendingCost{};
 struct {void record(decltype(cost)){} } costTrace;
 for(unsigned i=3000;i<=183001;++i){
   bool budgetActive=i<=183000;
   struct {bool sealed;} linkProbe{i==183000};
   struct {unsigned seq,workUs;} s{i,0};
   cost.seq=i<=5003 ? i:0;
   unsigned wake=i==9000?500:10;
   unsigned t=deadline+wake;
   unsigned slack=i==157155?0:i==3100?4820:i==8000?6010:6100;
   unsigned ready=deadline+TICK_US-slack;
   unsigned check=t+(i==8400?500:2900);
   unsigned start=t,readStart=t+100,sampleUs=t+300;
   unsigned budgetCheck=i==157155 ? ready-50:check;
   s.workUs=budgetCheck-t+10;
   unsigned calls=0;
   unsigned statsCalls=budgetActive+(cost.seq || pendingCost.seq);
   auto micros=[&](){return ++calls<=statsCalls?ready-40:ready;};
   if(i>=183000)empty();
   /* exact scheduled tail */
   assert(calls==statsCalls+2);
 }
 assert(overruns==1);
 auto good=m2page::read(r);
 assert(good!=m2page::Reply{} && m2page::read(r)==good);
 linkFrozen=0;empty();linkFrozen=1;
 detailFrozen=0;empty();detailFrozen=1;
 m2boot::ready=0;empty();m2boot::ready=1;
 m2bus::fail=true;empty();m2bus::fail=false;
 bound=false;empty();bound=true;
 r[4]++;empty();r[4]--;
 r[28]--;empty();r[28]++;
 r[24]++;empty();r[24]--;
 linkProbe.m[0]--;empty();linkProbe.m[0]++;
 assert(m2page::read(r)==good);
 assert(fwrite(good.data(),1,good.size(),stdout)==good.size());
 for(unsigned bad=0;bad<3;++bad){
    m2budget::Trace b{};
    b.record({3000,10000,0,1,2,3,4,5,6,7},false);
    b.record({3001u+(bad==0),20000u+(bad==1),10000,10001,10002,10003,10004,
              10005,10006,10007u-2*(bad==2)},true);
    assert(b.broken && !b.read(0,m2boot::id,3001));
 }
}
"""


def compile_page(root, stage, stamp_expected, post):
    sketch = root / "sketch"
    stamp, _ = stage(BASE, sketch)
    if stamp.encode() != stamp_expected:
        raise ValueError("J1 stamp")
    ino = (sketch / "sketch.ino").read_text()
    pre = (PRE[:PRE.index("namespace m2window")]
           + '#include "m2_window_trace.h"\n#include "m2_link_observe.h"\n'
           + '#include "m2_rx_cycle.h"\n'
           + PRE[PRE.index("namespace m2consume"):PRE.index("uint32_t readCapture")]
           + PRE[PRE.index("int commandMu;"):])
    cpp = root / "test.cpp"
    cpp.write_text(pre + PRELUDE.replace("} capture,costTrace,", "int refused=0;} capture,costTrace,")
                   + 'static constexpr char m2QuerySource[]="' + stamp + '";\n'
                   + ino[ino.index('#include "m2_retry_board.h"'):ino.index('#include "m2_page_trace.h"')]
                   + post.replace("/* exact scheduled tail */", ino[
                       ino.index("    deadline += TICK_US;", ino.index("k_sem_give(&reportReady);", ino.index("m2budget::Row budget"))):
                       ino.index("    if (remaining > 0)", ino.index("budget.ready=pendingCost.ready"))]))
    exe = root / "test"
    subprocess.run(["clang++", "-std=c++17", "-I", sketch, "-I", sketch / LIB,
                    cpp, "-o", exe], check=True)
    return exe


def page():
    with tempfile.TemporaryDirectory() as tmp:
        exe = compile_page(Path(tmp), stage, reader.STAMP, POST)
        header = HEADER.pack(b"M2P1", TAG, 109, reader.OFFSET, 40)
        data = subprocess.check_output([exe], input=header, timeout=10)
        if len(data) != 192 or data[:32] != header:
            raise ValueError("page header")
        return list(struct.unpack_from("<40I", data, 32))


class Budget(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.words = page()

    def test_deadline_wrap_and_thresholds(self):
        result = reader.decode(self.words, BOOT, 183000)
        self.assertEqual(self.words[2:6], [180001, 1, 2, 3])
        self.assertFalse(result["hardware_clearance"])
        self.assertEqual([r["seq"] for r in result["rows"].values()], [157155, 8400, 9000])

    def test_corruption(self):
        for i in (0, 1, 2, 3, 4, 5, 6, 10, 14, 18, 19, 25, 32):
            bad = self.words.copy()
            bad[i] = 0
            with self.subTest(i=i), self.assertRaises(ValueError):
                reader.decode(bad, BOOT, 183000)

    def test_binding(self):
        request = b"M2Q1" + bytes(range(16))
        raw = request*2 + reader.STAMP + BOOT + bytes(92)
        nonce = bytes(range(16))
        _, tag = reader.identity(raw, nonce)
        marker = [0x4d324231, *struct.unpack("<4I", tag), 8, 2, 0, 2999, 123,
                  1000000, 1000000, 0, 0]
        ids = [0x4d324c31, 123, 8, 12, 13, 0, *struct.unpack("<4I", BOOT)]
        ref = [0x4D325231, 0, 0, 183000, 183000, 8, *struct.unpack("<4I", BOOT)] + [0]*30
        pages = {3239: marker, 5306: ref, 5346: ids, 5356: [0x4D325831]+ref[1:],
                 5396: self.words}
        args = dict(binding=b"M2I2"+tag+reader.STAMP+BOOT, preflight=raw, nonce=nonce,
                    incident=dict(first_refusal=0, final_tick=183000, rows=[]),
                    session=8, reconnects=2, link_ids=[12, 13])

        def read(corrupt=None, **changes):
            seen = set()
            def span(start, count):
                words = pages[start].copy()
                self.assertEqual(len(words), count)
                if start == corrupt and start in seen:
                    words[-1] ^= 1
                seen.add(start)
                return words
            span.tag = tag
            return reader.read_frozen(span, **(args | changes))

        self.assertEqual(read()["decoded"]["ticks"], 180001)
        for start in pages:
            with self.assertRaises(ValueError):
                read(start)
        for changes in (dict(preflight=raw[:-1]+b"x"), dict(nonce=BOOT),
                        dict(session=9), dict(link_ids=[13, 12]), dict(binding=b"")):
            with self.assertRaises(ValueError):
                read(**changes)
