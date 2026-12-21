import struct
import subprocess
import tempfile
import unittest
import uuid
from pathlib import Path

import m2_disarm_timing as timing
import m2_stage_reader
from m2_page_reader import HEADER, Pages
from m2_window_trace import LIB
from test_m2_terminal_trace import BASE, PRE, TAG

BOOT = bytes(range(1, 17))
ARGS = {
    "boot": BOOT,
    "tag": TAG,
    "ordinal": 109,
    "binding": b"M2I2" + TAG + timing.STAMP + BOOT,
}

PRELUDE = r"""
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

POST = r"""
#include "m2_page_trace.h"
int main(){
 std::vector<uint8_t> r(32);
 assert(fread(r.data(),1,32,stdin)==32);
 for(int i=0;i<16;i++)m2boot::id[i]=i+1;
 auto empty=[&](){assert(m2page::read(r)==m2page::Reply{});};
 linkFrozen=detailFrozen=m2boot::ready=1;
 for(unsigned repeat:{0u,3001u,3055u,5002u,5003u}){
    stageLog={};
    for(unsigned i=3000;i<=5003;++i){
        unsigned t=0xfffff000u+10000*(i-(repeat?repeat:5002));
        stageLog.record(i,{t,t+10,t+20,t+30,t+40,t+600,t-(i==repeat?10100:100),t+650,t+670,t+700});
        stageLog.cost(i,i==3149?7:1);
        if(i<5003)empty();
    }
    linkFrozen=0;empty();linkFrozen=1;
    detailFrozen=0;empty();detailFrozen=1;
    m2boot::ready=0;empty();m2boot::ready=1;
    m2bus::fail=true;empty();m2bus::fail=false;
    bound=false;empty();bound=true;
    r[4]++;empty();r[4]--;
    r[28]--;empty();r[28]++;
    r[24]++;empty();r[24]--;
    auto good=m2page::read(r);
    assert(m2page::read(r)==good);
    assert(fwrite(good.data(),1,good.size(),stdout)==good.size());
    stageLog.record(5005,{});empty();
 }
}
"""


@unittest.skipUnless(BASE.exists(), "requires local rt02 archive")
class Timing(unittest.TestCase):
    def test_page(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            sketch = root / "sketch"
            source, _ = timing.stage(BASE, sketch)
            self.assertEqual(source.encode(), timing.STAMP)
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
            test = root / "test.cpp"
            test.write_text(
                pre
                + PRELUDE
                + ino[
                    ino.index('#include "m2_retry_board.h"') : ino.index(
                        '#include "m2_page_trace.h"'
                    )
                ]
                + POST
            )
            exe = root / "test"
            subprocess.run(
                [
                    "clang++",
                    "-std=c++17",
                    "-I",
                    sketch,
                    "-I",
                    sketch / LIB,
                    test,
                    "-o",
                    exe,
                ],
                check=True,
            )
            request = HEADER.pack(b"M2P1", TAG, 109, timing.OFFSET, 40)
            data = subprocess.check_output([exe], input=request)
            self.assertEqual(len(data), 5 * 192)
            for i, trigger in enumerate([0, 3001, 3055, 5002, 5003]):
                page = data[192 * i : 192 * i + 192]
                out = timing.decode(page, **ARGS)
                words = list(struct.unpack("<40I", page[32:]))
                schedule = {"rows": {}, "no_sleep": 0}

                def joint(words=words, schedule=schedule):
                    return m2_stage_reader.joint(words, BOOT, {"rows": []}, schedule)

                self.assertEqual(joint()["cross_checked_ticks"], [])
                seq = out["rows"][0]["seq"]
                peak = {"seq": seq, "start_us": words[10], "to_check_us": 700}
                schedule["rows"]["peak"] = peak
                self.assertEqual(joint()["cross_checked_ticks"], [seq])
                peak["to_check_us"] -= 1
                with self.assertRaisesRegex(ValueError, "stage/scheduler mismatch"):
                    joint()
                self.assertEqual(out["peak_record_us"], 7)
                self.assertEqual(out["peak_seq"], 3149)
                self.assertEqual(out["repeats"], int(bool(trigger)))
                self.assertEqual(
                    [r["seq"] for r in out["rows"] if r["age_us"] == 10700],
                    [trigger] if trigger else [],
                )
                self.assertEqual(out["rows"][1]["lock_us"], 20)
                self.assertFalse(out["hardware_clearance"])
                for bad in [0, 2, 3, 4]:

                    def call(offset, request, bad=bad, page=page):
                        ordinal = HEADER.unpack(request)[2]
                        if offset == 3239:
                            body = struct.pack(
                                "<14I",
                                0x4D324231,
                                *struct.unpack("<4I", TAG),
                                8,
                                2,
                                0,
                                2999,
                                40,
                                1000000,
                                1000000,
                                0,
                                0,
                            ) + bytes(104)
                        else:
                            body = page[32:]
                        if ordinal == bad:
                            body = bytes([body[0] ^ 1]) + body[1:]
                        return request + body

                    span = Pages(uuid.UUID(bytes=TAG), call)
                    params = {
                        "binding": ARGS["binding"],
                        "boot": BOOT,
                        "session": 8,
                        "reconnects": 2,
                    }
                    if not bad:
                        self.assertEqual(timing.read_frozen(span, **params), out)
                    else:
                        with self.assertRaises(ValueError):
                            timing.read_frozen(span, **params)
                for index in [0, 24, 32, 56, 79]:
                    bad = bytearray(page)
                    bad[index] ^= 128
                    with self.assertRaises(ValueError):
                        timing.decode(bytes(bad), **ARGS)
                with self.assertRaises(ValueError):
                    timing.decode(
                        page, **(ARGS | {"binding": b"M2I2" + TAG + b"0" * 64 + BOOT})
                    )
