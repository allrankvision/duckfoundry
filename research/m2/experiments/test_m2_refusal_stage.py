import struct
import subprocess
import tempfile
import unittest
from pathlib import Path

import m2_refusal_reader as reader
import m2_refusal_stage
from test_m2_disarm_timing import BASE, BOOT, HEADER, LIB, PRE, PRELUDE, TAG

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
    refusalLog={};
    linkProbe.m[0]=last;
    incident.refused=0;
    for(unsigned i=3000;i<=last;++i){
        if(target && i>=target+delay)incident.refused=target;
        unsigned t=0xffffff00u+10000*(i-target);
        refusalLog.push(i,{t,t+10,t+20,t+30,t+40,t+600,t-100,t+650,t+670,t+700},incident.refused);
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
    assert(m2page::read(r)==good);
    assert(fwrite(good.data(),1,good.size(),stdout)==good.size());
 }
 refusalLog={};refusalLog.push(3001,{},0);empty();
}
"""


def simulate(cases):
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        sketch = root / "sketch"
        source, _ = m2_refusal_stage.stage(BASE, sketch)
        if source.encode() != reader.STAMP:
            raise ValueError("R1 source")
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
            + PRELUDE.replace(
                "} capture,costTrace,voltageTrace,incident,linkProbe;",
                "int refused=0;} capture,costTrace,voltageTrace,incident,linkProbe;",
            )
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
        request = HEADER.pack(b"M2P1", TAG, 109, reader.OFFSET, 40)
        data = subprocess.check_output(
            [exe],
            input=request
            + "".join(f"{t} {end} {delay}\n" for t, end, delay in cases).encode(),
        )
        if len(data) != 192 * len(cases):
            raise ValueError("length")
        for i in range(len(cases)):
            if data[i * 192 : i * 192 + 32] != request:
                raise ValueError("header")
            yield list(struct.unpack_from("<40I", data, i * 192 + 32))


@unittest.skipUnless(BASE.exists(), "requires local rt02 archive")
class Refusal(unittest.TestCase):
    def test_refusal(self):
        cases = [(157155, 183350, d) for d in range(11)] + [
            (0, 183350, 0),
            (3000, 183350, 1),
            (183350, 183350, 2),
            (183349, 183350, 2),
        ]
        for (target, last, delay), w in zip(cases, simulate(cases), strict=True):
            incident = {"final_tick": last, "first_refusal": target or None, "rows": []}
            result = reader.review(w, BOOT, incident)
            status = (
                "no_refusal"
                if not target
                else "incomplete"
                if target == last
                else "overwritten"
                if delay > 7
                else "covered"
            )
            self.assertEqual(result["status"], status)
            if status == "covered":
                start = max(3000, target - 1)
                self.assertEqual(
                    [r["seq"] for r in result["rows"]], list(range(start, start + 3))
                )
                self.assertEqual(
                    next(r["check_us"] for r in result["rows"] if r["seq"] == target),
                    444,
                )
            else:
                self.assertEqual(result["rows"], [])
            for k in (0, 1, 2, 4, 5, 6, 19):
                bad = w.copy()
                bad[k] ^= 0x80000000
                with self.assertRaises(ValueError):
                    reader.review(bad, BOOT, incident)

    def test_bound(self):
        incident = {"final_tick": 183000, "first_refusal": 157155, "rows": []}
        (words,) = simulate([(157155, 183000, 1)])
        marker = [
            0x4D324231,
            *struct.unpack("<4I", TAG),
            8,
            2,
            0,
            2999,
            1,
            1000000,
            1000000,
            0,
            0,
        ]
        for change in ("none", "payload", "session", "binding"):
            spans = iter(
                [
                    (3239, marker),
                    (5306, words),
                    (5306, words[:-1] + [words[-1] + int(change == "payload")]),
                    (3239, marker),
                ]
            )

            def span(offset, n, spans=spans, change=change):
                expected, data = next(spans)
                self.assertEqual((offset, n), (expected, len(data)))
                data = data.copy()
                if change == "session" and offset == 3239:
                    data[5] += 1
                return data

            span.tag = TAG
            args = {
                "binding": b"M2I2"
                + TAG
                + reader.STAMP
                + BOOT
                + b"x" * int(change == "binding"),
                "boot": BOOT,
                "incident": incident,
                "session": 8,
                "reconnects": 2,
            }
            if change == "none":
                self.assertEqual(
                    reader.read_frozen(span, **args)["words"], tuple(words)
                )
            else:
                with self.assertRaises(ValueError):
                    reader.read_frozen(span, **args)
