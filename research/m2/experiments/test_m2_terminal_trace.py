import os
import subprocess
import tempfile
import unittest
from pathlib import Path

import m2_terminal_reader as reader
import m2_terminal_trace as stage
from m2_page_reader import HEADER, SIZE

BASE = (
    Path(__file__).resolve().parents[1]
    / "runs/m2-controller-20261219-p0-rt02/probe01/sketch"
)
TAG = b"X" * 16
ARGS = {
    "binding": b"M2I1" + TAG + reader.STAMP,
    "tag": TAG,
    "ordinal": 105,
    "session": 8,
    "reconnects": 2,
    "command": 0,
}

PRE = r"""
#include <cstdint>
#include <vector>
#include <cstdio>
#include <cassert>
using atomic_t=int;
#define ATOMIC_INIT(x) x
int atomic_get(int*p){return *p;}
void atomic_set(int*p,int x){*p=x;}
namespace MsgPack { template<class T>using bin_t=std::vector<T>; }
namespace m2capture {constexpr unsigned Offset=3239,Magic=0x4d324231,Width=14;}
namespace m2rt {constexpr unsigned Words=142;}
namespace m2window {constexpr unsigned Magic=1,Capacity=96,Header=8,Width=18;}
namespace m2consume {constexpr unsigned Capacity=64,Header=10,W=8,T=11;}
namespace m2incident {constexpr unsigned Offset=3253,Magic=2,Capacity=40,Header=8,Width=18;}
namespace m2voltage {constexpr unsigned Offset=3981,Magic=3,Words=85;}
namespace m2cost {constexpr unsigned Offset=4066,Magic=4,Words=120;}
constexpr unsigned windowWords=1736;
unsigned session=8,resets=2;
bool bound=true,busy=false;
uint32_t readCapture(uint32_t i){
 if(i==3239 && bound)return m2capture::Magic;
 if(i>=3240&&i<=3243)return 0x58585858;
 if(i==3247)return 2999;
 return 0;
}
int commandMu;
#define K_NO_WAIT 0
int k_mutex_lock(int*,int){return busy;}
void k_mutex_unlock(int*){}
bool bridgeSessionReady(){return bound;}
int registeredSession=8,bridgeReconnects=2;
"""
POST = r"""
#include "m2_page_trace.h"
int main(){
 std::vector<uint8_t> request(32);
 assert(fread(request.data(),1,32,stdin)==32);
 auto page=[&](){return m2page::read(request);};
 auto emit=[&](){auto r=page();assert(fwrite(r.data(),1,r.size(),stdout)==r.size());};
 assert(page()==m2page::Reply{});
 auto &t=terminalTrace;
 t.receive(0,1,8,2,99);
 assert(page()==m2page::Reply{});
 t.receive(0,0,8,2,0xfffffff0u);
 emit();
 auto save=t;
 t.receive(1,77,8,2,15);
 assert(!t.select(0,0,0xfffffff0u,5005,16,2));
 emit();
 t=save;
 assert(!t.select(0,0,99,5005,16,1));
 assert(t.select(0,0,0xfffffff0u,5005,16,1));
 emit();
 t.adopted(20);
 emit();
 t.receive(0,0,8,2,33);
 emit();
 busy=true;assert(page()==m2page::Reply{});busy=false;
 registeredSession++;assert(page()==m2page::Reply{});registeredSession--;
 bridgeReconnects++;assert(page()==m2page::Reply{});bridgeReconnects--;
 bound=false;assert(page()==m2page::Reply{});bound=true;
 request[4]++;assert(page()==m2page::Reply{});request[4]--;
 request[28]--;assert(page()==m2page::Reply{});
}
"""


class TerminalTest(unittest.TestCase):
    def test_page(self):
        if not BASE.exists():
            self.skipTest("requires pinned rt02")
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            sketch = root / "sketch"
            stamp, _ = stage.stage(BASE, sketch)
            self.assertEqual(stamp.encode(), reader.STAMP)
            ino = (sketch / "sketch.ino").read_text()
            self.assertIn("No path from a received payload", ino)
            self.assertIn("cmd.mode == DISARM &&", ino)
            cpp = root / "page.cpp"
            cpp.write_text(
                PRE
                + ino[
                    ino.index('#include "m2_terminal_trace.h"') : ino.index(
                        '#include "m2_page_trace.h"'
                    )
                ]
                + POST
            )
            exe = root / "run"
            subprocess.run(
                [
                    os.getenv("CXX", "c++"),
                    "-std=c++17",
                    "-I",
                    str(sketch),
                    str(cpp),
                    "-o",
                    str(exe),
                ],
                check=True,
            )
            data = subprocess.check_output(
                [str(exe)],
                input=HEADER.pack(b"M2P1", TAG, 105, reader.OFFSET, reader.WORDS),
            )
            self.assertEqual(len(data), 5 * SIZE)
            pages = [data[i : i + SIZE] for i in range(0, len(data), SIZE)]
            seen, over, pick, take, repeat = [reader.review(p, **ARGS) for p in pages]
            self.assertFalse(seen["selected"])
            self.assertTrue(over["overwritten"])
            self.assertFalse(pick["adopted"])
            self.assertEqual(take["rx_to_adoption_us"], 36)
            self.assertTrue(repeat["repeated_zero"])
            self.assertFalse(repeat["request_identity_verified"])
            self.assertFalse(take["hardware_clearance"])
            for patch in (
                {"session": 9},
                {"reconnects": 3},
                {"command": 1},
                {"ordinal": 106},
                {"tag": b"Y" * 16},
                {"binding": b"M2I1" + TAG + b"0" * 64},
            ):
                with self.assertRaises(ValueError):
                    reader.review(pages[3], **(ARGS | patch))
            for i in (32, 36, 72, 191):
                bad = bytearray(pages[3])
                bad[i] ^= 1
                with self.assertRaises(ValueError):
                    reader.review(bytes(bad), **ARGS)
