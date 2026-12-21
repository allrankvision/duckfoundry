"""Build the staged binding callback locally with the target MsgPack library."""

import os
import subprocess
import tempfile
import unittest
from pathlib import Path

import m2_readout as wire
import m2_restore_audit as audit
import m2_runtime_stamp as stamp

ROOT = Path(__file__).resolve().parents[1]


class StampTest(unittest.TestCase):
    def test_staged_reply(self):
        original = ROOT / "runs/m2-controller-20261219-p0-rt02/probe01/sketch"
        deps = ROOT / ".tools/unoq-bench-build/data/internal"
        if not original.exists() or not deps.exists():
            self.skipTest("requires rt02 and target compiler libraries")
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            sketch = root / "sketch"
            source, pin = stamp.stage(original, sketch)
            self.assertEqual(pin, audit.CANDIDATE)
            self.assertEqual(source.encode(), wire.SOURCE_ID)
            ino = sketch / "sketch.ino"
            s = ino.read_text()
            self.assertIn('provideRoute("duck_m2_tag", bindCapture);', s)
            ino.write_text(s.replace(source, "0" * 64))
            self.assertEqual(stamp.index(sketch), source)
            ino.write_text(s)
            section = s[
                s.index("static uint32_t bindOnce(") : s.index(
                    "static uint32_t readCapture("
                )
            ]
            cpp = root / "bind.cpp"
            cpp.write_text(PRE + section + POST)
            includes = [sketch / "libraries/Arduino_RouterBridge/src"]
            for name in ("ArxContainer", "ArxTypeTraits", "DebugLog", "MsgPack"):
                (path,) = deps.glob(f"{name}_*/{name}")
                includes.append(path)
            exe = root / "bind"
            subprocess.run(
                [
                    os.environ.get("CXX", "clang++"),
                    "-std=c++17",
                    "-fsanitize=address,undefined",
                    "-fno-sanitize-recover=all",
                    *(f"-I{p}" for p in includes),
                    cpp,
                    "-o",
                    exe,
                ],
                check=True,
            )
            payload = subprocess.check_output([exe], timeout=5)
            self.assertEqual(
                payload, b"\xc4\x54" + wire.binding_bytes(bytes(range(16)))
            )


PRE = r"""
#include <array>
#include <cassert>
#include <cstdio>
#include <cstring>
#include <MsgPack.h>
#include "m2_capture_trace.h"
namespace m2bus { bool fault=false; bool failed(){ return fault; } }
static m2capture::Capture capture;
bool ready=true, busy=false;
bool bridgeSessionReady(){return ready;}
int commandMu=0, registeredSession=5, bridgeReconnects=0;
int atomic_get(int *p){return *p;}
constexpr int K_NO_WAIT=0;
int k_mutex_lock(int*,int){return busy;}
void k_mutex_unlock(int*){}
unsigned micros(){return 123;}
"""
POST = r"""
int main(){
  MsgPack::bin_t<uint8_t> arg;
  std::array<uint8_t,84> none{};
  for(int i=0;i<16;++i){assert(bindCapture(arg)==none); arg.push_back(i);}
  ready=false; assert(bindCapture(arg)==none); ready=true;
  busy=true; assert(bindCapture(arg)==none); busy=false;
  m2bus::fault=true; assert(bindCapture(arg)==none); m2bus::fault=false;
  assert(!capture.words[0]);
  auto reply=bindCapture(arg);
  assert(capture.words[0]==m2capture::Magic && capture.words[1]==0x03020100);
  assert(bindCapture(arg)==none);
  MsgPack::Packer p;
  p.serialize(reply);
  fwrite(p.data(),1,p.size(),stdout);
}
"""
