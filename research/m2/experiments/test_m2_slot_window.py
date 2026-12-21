"""Replay the staged command-lock hooks and page reader, with no device I/O."""
import hashlib
import struct
import subprocess
import tempfile
import unittest
import uuid
from pathlib import Path

import m2_incident_reader as incident
import m2_slot_reader as reader
from m2_page_reader import HEADER, Pages
from m2_slot_window import stage
from test_m2_cycle_budget import BASE, BOOT, TAG, compile_page

host = reader.early.host
POST = r"""
#include "m2_page_trace.h"
int main(){
 unsigned mode,jump,final;
 assert(fread(&mode,4,1,stdin)==1 && fread(&jump,4,1,stdin)==1 && fread(&final,4,1,stdin)==1);
 for(int i=0;i<16;i++)m2boot::id[i]=i+1;
 m2boot::ready=1;
 linkProbe.m[0]=final;
 uint32_t receivedBatch=0;
 struct {uint32_t seq=0,sourceUs=0;} cmd;
 auto clock=[&](unsigned tick){return (tick-jump)*10000u;};
 auto send=[&](unsigned id,unsigned src,unsigned stamp,bool valid=true){
    const auto origin=8u, entryUs=stamp, latestCommandRxUs=stamp;
    if(valid){cmd={id,clock(src)+200};++receivedBatch;}
    /* write hook */
 };
 auto pick=[&](unsigned tick){
    uint32_t seq=tick-1,start=clock(tick),pickedUs=start+100;
    bool got=receivedBatch!=0;
    /* pick hook */
    receivedBatch=0;
 };
 for(unsigned t=2999;t<=final;++t){
    if(t==jump-4)send(2678,t-1,clock(t)+10);
    if(t==jump){
       if(mode==4)send(0,0,0,false);
       if(mode==5)slotWindow.reject(true);
       if(mode==6)for(unsigned k=0;k<70;++k)send(2679,t-3,clock(t)+90);
       if(mode==7)++bridgeReconnects;
       if(mode==8)++receivedBatch;
       if(mode==0 || mode==3)send(2679,t-3,clock(t)+100);
       if(mode!=3)send(2680,t-1,clock(t)+100);
    }
    if(mode==3 && t==jump+1)send(2680,jump-1,clock(t)+10);
    pick(t);
    if(t==jump && mode==1)send(2679,t-3,clock(t)+100);
 }
 // A callback after the last pick must never be treated as selected.
 send(9999,final,clock(final)+700);
 linkFrozen=1;
 if(!slotWindow.sealed.load())assert(!readCapture(m2slot::Offset));
 pick(final+1);
 assert(!readCapture(m2slot::Offset));
 detailFrozen=1;
 assert(readCapture(m2slot::Offset)==m2slot::Magic);
 uint32_t size=m2slot::Header+readCapture(m2slot::Offset+3)*m2slot::Width;
 assert(!m2page::validSpan(m2slot::Offset+size-1,2));
 assert(!m2page::validSpan(m2slot::Offset-1,2));
 assert(!m2page::validSpan(m2slot::Offset,41));
 assert(!m2page::validSpan(UINT32_MAX,1));
 for(unsigned i=0;i<size;i+=40){
    unsigned n=size-i>40?40:size-i;
    std::vector<uint8_t> r(32);
    memcpy(r.data(),"M2P1XXXXXXXXXXXXXXXX",20);
    auto put=[&](unsigned j,unsigned v){memcpy(r.data()+j,&v,4);};
    put(20,1+i/40);put(24,m2slot::Offset+i);put(28,n);
    auto good=m2page::read(r);
    assert(good!=m2page::Reply{} && m2page::read(r)==good);
    auto empty=[&](){assert(m2page::read(r)==m2page::Reply{});};
    r[4]++;empty();r[4]--;
    bound=false;empty();bound=true;
    m2bus::fail=true;empty();m2bus::fail=false;
    m2boot::ready=0;empty();m2boot::ready=1;
    assert(fwrite(good.data(),1,good.size(),stdout)==good.size());
 }
}
"""


def build(root, *, compact=False):
    tmp = root / "hooks"
    generate, stamp = stage, reader.STAMP
    if compact:
        from m2_slot_compact import stage as generate
        stamp = reader.COMPACT_STAMP
    generate(BASE, tmp)
    ino = (tmp / "sketch.ino").read_text()
    write = ino[ino.index("  if(valid)slotWindow.write"):ino.index("  if(valid && capture.closed")]
    pick = ino[ino.index("    slotWindow.pick"):ino.index("    const bool terminalPicked")]
    post = POST.replace("/* write hook */", write).replace("/* pick hook */", pick)
    if compact:
        for name in ("Offset", "Width", "Magic"):
            post = post.replace("m2slot::"+name, "m2compact::"+name)
        post = post.replace("int main(){", """int main(){
        m2slot::Event e{3,100,10,10-65535u,0,0,255};
        assert(m2compact::encode(e,3,163)==0xff40ffffu);
        assert(m2compact::encode(e,3,164)==UINT32_MAX);
        assert(m2compact::encode(e,4,163)==UINT32_MAX);
        e.begin--;
        assert(m2compact::encode(e,3,163)==UINT32_MAX);
        e.begin++;e.batch++;
        assert(m2compact::encode(e,3,163)==UINT32_MAX);""")
    return compile_page(root, generate, stamp, post)


def fixture(exe, mode, jump=5955, final=183000):
    replies = subprocess.check_output([exe], input=struct.pack("<III", mode, jump, final), timeout=8)
    compact = struct.unpack_from("<I", replies, HEADER.size)[0] == reader.COMPACT_MAGIC
    offset = reader.COMPACT_OFFSET if compact else reader.OFFSET
    width = reader.COMPACT_WIDTH if compact else reader.WIDTH

    def call(start, request):
        i = 192*((start-offset)//40)
        return replies[i:i+192]
    page = Pages(uuid.UUID(bytes=TAG), call)
    words = page(offset,
                 reader.HEADER + width * struct.unpack_from("<I", replies, 44)[0])
    raw = host.HEAD.pack(b"M2H1", host.ROW.size, 6, 0)
    for i in range(3):
        src = jump-5+2*i
        ns = 100_000_000+i*20_000_000
        for tx in (0, 1):
            t = ns+1000*tx
            raw += host.ROW.pack(2*i+tx+1, host.TX if tx else host.RX,
                                 host.SENT if tx else host.PUBLISHED, 1, src,
                                 ((src-jump)*10000+200) & reader.MASK, 2678+i if tx else 0, 0,
                                 *([t]*8), ns, t-6_000_000 if i and tx else 0)
    return words, raw


ARGS = dict(boot=BOOT, session=8, reconnects=2, final=183000)


def paired_incident(jump=5955):
    """Separate M2I1 input with a known overwritten command at the trigger."""
    words = [incident.MAGIC, 40, 18, 40, jump, incident.GAP | incident.REPLACED,
             jump+12, 183000]
    prior = (0, 0, 0)
    for tick in range(jump-27, jump+13):
        start = (tick-jump)*10000
        batch = {jump-4: 1, jump: 2}.get(tick, 0)
        command = (2678 if batch == 1 else 2680, start-9800, start+(10 if batch == 1 else 100)) if batch else (0, 0, 0)
        row = (tick, start, start+100, start+120, start+150, start+200, start+300,
               batch, *command, *prior, 4+2*bool(batch)+bool(prior[0]), 8, 2, 0)
        words.extend(n & reader.MASK for n in row)
        if batch:
            prior = (*command[:2], start+300)
    return incident.decode(words, [0]*5+[8, 2, 2**32-300000], [], {})


class SlotWindow(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.exe = build(Path(tmp.name))

    def test_equal_clock_different_lock_order(self):
        for mode, expected in enumerate(("overwritten_in_jump_batch", "late_after_jump_pick",
                                         "no_matching_write_in_window")):
            for jump in (3064, 5955, 157155, 182998, 183000):
                with self.subTest(mode=mode, jump=jump):
                    result = reader.review(*fixture(self.exe, mode, jump), **ARGS)
                    case, = result["jumps"]
                    self.assertEqual(result["trigger"], jump)
                    self.assertEqual(result["picks"][1], min(183000, jump+8))
                    self.assertEqual(case["skipped"], 2679)
                    self.assertEqual(case["finding"], "no_matching_write_in_window"
                                     if mode == 1 and jump == 183000 else expected)
                    self.assertFalse(result["hardware_clearance"])

    def test_end_without_jump(self):
        result = reader.review(*fixture(self.exe, 3, 182998), **ARGS)
        self.assertEqual(result["jumps"], [])
        self.assertIsNone(result["trigger"])

    def test_incomplete(self):
        for mode in (4, 5, 6, 7, 8):
            with self.subTest(mode=mode), self.assertRaisesRegex(ValueError, "rejected|inconsistent"):
                reader.review(*fixture(self.exe, mode), **ARGS)

    def test_wrong_page_or_host(self):
        w, raw = fixture(self.exe, 0)
        for i in (0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 12, 13, 14, 15, 16, 20, 21, -7, -6, -3, -1):
            bad = w.copy()
            bad[i] ^= 1
            with self.subTest(i=i), self.assertRaises(ValueError):
                reader.review(bad, raw, **ARGS)
        with self.assertRaises(ValueError):
            reader.review(w, fixture(self.exe, 0, 5956)[1], **ARGS)

    def test_independent_tick_evidence(self):
        w, raw = fixture(self.exe, 0)
        paired = paired_incident()
        result = reader.review(w, raw, incident=paired, **ARGS)
        self.assertEqual(result["incident_overlap"], list(range(5955-27, 5955+9)))
        self.assertEqual(reader.review(w, raw, incident=paired_incident(5000),
                                       **ARGS)["incident_overlap"], [])
        # A 1 us change is consistent in isolation. Only the overlap disproves it.
        w[-5] += 1
        self.assertEqual(reader.review(w, raw, **ARGS)["incident_overlap"], [])
        with self.assertRaisesRegex(ValueError, "incident tick"):
            reader.review(w, raw, incident=paired, **ARGS)
        w[-5] -= 1
        paired["rows"][27] = paired["rows"][27]._replace(rx=99)
        with self.assertRaisesRegex(ValueError, "incident write"):
            reader.review(w, raw, incident=paired, **ARGS)

    def test_bound_two_pass(self):
        w, raw = fixture(self.exe, 0)
        request = b"M2Q1"+bytes(range(16))
        preflight = request*2+reader.STAMP+BOOT+bytes(92)
        nonce = bytes(range(16))
        tag = hashlib.sha256(b"M2Q1-trial"+preflight+nonce).digest()[:16]
        binding = b"M2I2"+tag+reader.STAMP+BOOT
        marker = [0x4D324231, *struct.unpack("<4I", tag), 8, 2, 0, 2999, 123,
                  1000000, 1000000, 0, 0]
        def run(corrupt=None):
            def span(start, size):
                if start == 3239:
                    return marker
                i = start-reader.OFFSET
                rows = w[i:i+size]
                if corrupt == "page" and size == len(w):
                    rows[-1] ^= 1
                return rows
            span.tag = tag
            return reader.read_frozen(span, raw, binding=binding, preflight=preflight,
                                      nonce=BOOT if corrupt == "nonce" else nonce,
                                      session=8, reconnects=2, final=183000)
        self.assertEqual(run()["decoded"]["trigger"], 5955)
        for change in ("page", "nonce"):
            with self.assertRaises(ValueError):
                run(change)
