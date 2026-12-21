"""Compile the staged read handler with simulated peripherals and real transport separately."""
import struct
import subprocess
import tempfile
import unittest
from pathlib import Path

import m2_rx_cycle
import m2_rx_reader as reader
from test_m2_disarm_timing import BASE, BOOT, HEADER, LIB, PRE, PRELUDE, TAG
from test_m2_serial_restart import run

POST = r"""
#include "m2_page_trace.h"
int main(){
 std::vector<uint8_t> r(32);
 assert(fread(r.data(),1,32,stdin)==32);
 for(int i=0;i<16;i++)m2boot::id[i]=i+1;
 auto empty=[&](){assert(m2page::read(r)==m2page::Reply{});};
 linkFrozen=detailFrozen=m2boot::ready=1;
 unsigned target,last,delay;
 while(scanf("%u%u%u",&target,&last,&delay)==3){
    refusalLog={};rxLog={};
    linkProbe.m[0]=last;
    incident.refused=0;
    m2rx::Trace trace;
    for(unsigned i=3000;i<=last;++i){
        if(target && i>=target+delay)incident.refused=target;
        unsigned t=0xffffff00u+10000*(i-target);
        refusalLog.push(i,{t,t+10,t+20,t+30,t+40,t+600,t-100,t+650,t+670,t+700},incident.refused);
        trace.begin(t+701);
        trace.acquired(t+702);
        trace.finish(t+703,i==target?17:0,8);
        if(refusalLog.last==i)
          rxLog.ring[i%m2refusal::Depth]=trace.snapshot([&]{return t+704;});
    }
    incident.refused=target;
    linkFrozen=0;empty();linkFrozen=1;
    detailFrozen=0;empty();detailFrozen=1;
    m2boot::ready=0;empty();m2boot::ready=1;
    m2bus::fail=true;empty();m2bus::fail=false;
    bound=false;empty();bound=true;
    r[4]++;empty();r[4]--;
    r[28]--;empty();r[28]++;
    r[24]++;empty();r[24]--;
    auto good=m2page::read(r);
    assert(m2page::read(r)==good && good!=m2page::Reply{});
    assert(fwrite(good.data(),1,good.size(),stdout)==good.size());
    for(unsigned i=0;i<40;++i){
        auto x=readCapture(m2refusal::Offset+i);
        assert(fwrite(&x,4,1,stdout)==1);
    }
 }
 m2rx::Trace x;
 auto clock=[](){return 42u;};
 assert(!x.snapshot(clock).phase);
 x.begin(1);
 assert(x.snapshot(clock).phase==m2rx::Waiting);
 assert(!x.snapshot([&]{x.acquired(2);return 2u;}).phase);
 assert(x.snapshot(clock).phase==m2rx::Reading);
 x.finish(3,1,0);
 assert(x.snapshot(clock).phase==m2rx::Done);
}
"""


def pages(cases):
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        sketch = root / "sketch"
        stamp, _ = m2_rx_cycle.stage(BASE, sketch)
        if stamp.encode() != reader.STAMP:
            raise ValueError("X1 stamp")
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
                       + POST)
        exe = root / "test"
        subprocess.run(["clang++", "-std=c++17", "-I", sketch, "-I", sketch / LIB,
                        cpp, "-o", exe], check=True)
        header = HEADER.pack(b"M2P1", TAG, 109, reader.OFFSET, 40)
        data = subprocess.check_output([exe], input=header + "".join(
            f"{t} {end} {delay}\n" for t, end, delay in cases).encode(), timeout=10)
        if len(data) != 352 * len(cases):
            raise ValueError("page length")
        for offset in range(0, len(data), 352):
            if data[offset:offset+32] != header:
                raise ValueError("page header")
            yield [list(struct.unpack_from("<40I", data, offset+k)) for k in (32, 192)]


class RxCycle(unittest.TestCase):
    def test_transport(self):
        self.assertEqual(run(trace=True), run())

    def test_frozen(self):
        cases = [(3005, 3020, 1), (3005, 3020, 10), (0, 3020, 0), (3020, 3020, 0)]
        expected = ["covered", "overwritten", "no_refusal", "incomplete"]
        for (t, end, _), (page, ref), state in zip(cases, pages(cases), expected, strict=True):
            info = dict(final_tick=end, first_refusal=t, rows=[])
            result = reader.decode(page, ref, BOOT, info, 8)
            self.assertEqual(result["status"], state)
            if state != "covered":
                self.assertFalse(result["rows"])
                continue
            self.assertEqual([r["bytes_delta"] for r in result["rows"]], [None, 17, 0])
            for pos in (0, 1, 6, 22, 28, 29):
                bad = page.copy()
                bad[pos] += 1
                with self.assertRaises(ValueError):
                    reader.decode(bad, ref, BOOT, info, 8)
            page[20:30] = [0]*10
            rows = reader.decode(page, ref, BOOT, info, 8)["rows"]
            self.assertEqual(rows[1]["phase"], "unknown")
            self.assertIsNone(rows[2]["bytes_delta"])

    def test_bound_copies(self):
        page, ref = next(pages([(3005, 3020, 1)]))
        request = b"M2Q1" + bytes(range(16))
        raw = request * 2 + reader.STAMP + BOOT + bytes(92)
        nonce = bytes(range(16))
        boot, tag = reader.identity(raw, nonce)
        self.assertEqual(boot, BOOT)
        marker = [0x4d324231, *struct.unpack("<4I", tag), 8, 2, 0, 2999, 123,
                  1000000, 1000000, 0, 0]
        ids = [0x4d324c31, 123, 8, 12, 13, 0, *struct.unpack("<4I", BOOT)]
        args = dict(binding=b"M2I2"+tag+reader.STAMP+BOOT, preflight=raw, nonce=nonce,
                    incident=dict(first_refusal=3005, final_tick=3020, rows=[]),
                    session=8, reconnects=2, link_ids=[12, 13])

        def read(corrupt=None, **changes):
            seen = set()
            def span(start, count):
                words = {3239: marker, 5306: ref, 5346: ids, 5356: page}[start].copy()
                self.assertEqual(len(words), count)
                if start == corrupt and start in seen:
                    words[-1] ^= 1
                seen.add(start)
                return words
            span.tag = tag
            return reader.read_frozen(span, **(args | changes))

        self.assertEqual(read()["decoded"]["status"], "covered")
        for start in (3239, 5306, 5346, 5356):
            with self.assertRaises(ValueError):
                read(start)
        for changes in (dict(preflight=raw[:-1]+b"x"), dict(nonce=BOOT),
                        dict(session=9), dict(link_ids=[13, 12]), dict(binding=b"")):
            with self.assertRaises(ValueError):
                read(**changes)
