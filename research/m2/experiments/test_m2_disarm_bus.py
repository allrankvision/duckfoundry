"""Exercise the wire filter against a memory-only UART."""

import os
import subprocess
import tempfile
import unittest
from pathlib import Path

ATOMIC = """using atomic_t = int;
#define ATOMIC_INIT(x) (x)
inline void atomic_set(int *p, int v) { *p = v; }
inline int atomic_get(int *p) { return *p; }
"""

TEST = r"""
#include "m2_disarm_bus.h"
#include <cassert>
#include <cstdio>
#include <vector>
using Bytes = std::vector<uint8_t>;
struct Port {
    Bytes last;
    unsigned calls = 0;
    bool partial = false;
    size_t write(const uint8_t *p, size_t n) {
        ++calls;
        last.assign(p, p+n);
        return n - partial;
    }
} port;

Bytes packet(Bytes b, bool prefix=false) {
    b[1] = uint8_t(b.size()-1);
    uint8_t check = 255;
    for (auto v: b) check -= v;
    b.push_back(check);
    b.insert(b.begin(), prefix ? 3 : 2, 255);
    return b;
}
unsigned accepted=0, rejected=0;
void check(const Bytes &b, bool ok) {
    auto before = port.calls;
    m2bus::send(port,b.data(),b.size());
    assert(port.calls == before + ok);
    if (ok) { assert(port.last==b); ++accepted; }
    else { assert(m2bus::failed()); ++rejected; }
}
int main(int argc, char**) {
    const Bytes off = packet({254,0,3,40,0});
    assert(off == Bytes({255,255,254,4,3,40,0,210}));
    check(off,true);
    assert(!m2bus::failed());
    if (argc>1) {
        port.partial=true;
        m2bus::send(port,off.data(),off.size());
        assert(m2bus::failed() && port.calls==2);
        port.partial=false;
        check(off,true);
        assert(m2bus::failed());
        return 0;
    }
    std::vector<Bytes> good{off};
    for (int base: {10,20,30}) for (int i=0;i<5;++i) {
        auto id=uint8_t(base+i);
        for(int r: {40,0,1,3,4,13,14,15,18,19,20,62,63,65})
            for(bool prefix: {false,true})
                good.push_back(packet({id,0,2,uint8_t(r),1},prefix));
        for(int r: {16,17,28,29,33,38,21,22,44,45,46,47,48,49,50,51,69,70})
            good.push_back(packet({id,0,2,uint8_t(r),1}));
    }
    for(int r: {50,56})
        good.push_back(packet({254,0,130,uint8_t(r),uint8_t(r==50?2:10),
                               10,11,12,13,14,20,21,22,23,24,30,31,32,33,34}));
    for(auto &b: good) check(b,true);
    assert(!m2bus::failed() && good.size()==693);
    check(packet({254,0,3,40,1}),false);
    for(auto b: good) {
        for(auto &byte: b) for(unsigned bit=1;bit<256;bit*=2) {
            byte ^= bit; check(b,false); byte ^= bit;
        }
        check(b,true);
        assert(m2bus::failed());
    }
    for(int r=0;r<256;++r) for(int v=0;v<256;++v)
        check(packet({254,0,3,uint8_t(r),uint8_t(v)}),r==40 && !v);
    for(int id=0;id<256;++id)
        check(packet({uint8_t(id),0,3,40,0}),id==254);
    check(packet({254,0,3,40,0},true),false);
    check(packet({10,0,2,16,1},true),false);
    check(packet({10,0,2,40,2}),false);
    check(packet({10,0,2,255,1}),false);
    check(packet({254,0,2,40,1}),false);
    check(packet({254,0,131,42,2,10,0,0}),false);
    check(packet({10,0,11,0,0}),false);
    Bytes sync{254,0,130,56,10,11,10,12,13,14,20,21,22,23,24,30,31,32,33,34};
    check(packet(sync),false);
    sync[5]=10; sync[6]=11; sync[4]=2;
    check(packet(sync),false);
    for(size_t i=0;i<128;++i) check(Bytes(i,255),false);
    assert(!m2bus::allowed(nullptr,8));
    check(off,true);
    assert(m2bus::failed());
    printf("unique_legal=%zu forwarded=%u rejected=%u\n",good.size(),accepted,rejected);
}
"""


class DisarmBusTest(unittest.TestCase):
    def test_raw_frames(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)
            stub = path / "zephyr/sys/atomic.h"
            stub.parent.mkdir(parents=True)
            stub.write_text(ATOMIC)
            exe = path / "test"
            subprocess.run(
                [
                    os.environ.get("CXX", "clang++"),
                    "-std=c++17",
                    "-Wall",
                    "-Wextra",
                    "-Werror",
                    "-I",
                    tmp,
                    "-I",
                    str(Path(__file__).resolve().parent),
                    "-x",
                    "c++",
                    "-",
                    "-o",
                    str(exe),
                ],
                input=TEST,
                text=True,
                check=True,
            )
            subprocess.run([exe], check=True)
            subprocess.run([exe, "short"], check=True)


if __name__ == "__main__":
    unittest.main()
