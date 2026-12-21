"""Compile pinned original parser and periodic voltage packing on a fake UART."""

import argparse
import hashlib
import subprocess
import tempfile
from pathlib import Path

PINS = {
    "duck_config.h": "d533b5033f286848dfd5ce99b551ef2d0f53c38b956331729c7e6c7027756f4f",
    "scs_bus.h": "0ff2d7953d6a85939ab0900a3332369ad25836d91d239ba3f4397f68ea7e3ff5",
    "protocol.h": "9e841b271ed727c951a69cb4503ae0962f655f0cc40fbd1031b1ecd9c0bb918e",
    "sketch.ino": "30d832dab5e255895c9310d7017d3e2de22116acfce5d5c7870dfabb8c3cbcab",
}

PRE = r"""
#include <cassert>
#include <cstdio>
#include <cstring>
#include <vector>
#include "duck_config.h"
#include "protocol.h"
#include "m2_voltage_window.h"
Motor motors[15]{};
int motorsMu, K_FOREVER;
void k_mutex_lock(int*,int){}
void k_mutex_unlock(int*){}
uint32_t now;
uint32_t micros(){return now;}
struct {
  std::vector<uint8_t> data;
  unsigned i=0;
  int available(){return i<data.size();}
  uint8_t read(){return data.at(i++);}
} Serial1;
"""
MAIN = r"""
void reply(unsigned i,unsigned volts,unsigned fault=0){
  std::vector<uint8_t> b={255,255,MOTOR_IDS[i],12,0,255,7,0,0,0,0,uint8_t(volts),22,0,0};
  if(fault==1)b[4]=2;
  if(fault==2)b[14]=2;
  if(fault==3)b[6]=17;
  if(fault==4){b.resize(5);b[3]=2;b[4]=2;}
  uint8_t sum=0;
  for(unsigned j=2;j<b.size();++j)sum+=b[j];
  b.push_back(uint8_t(~sum)^(fault==5));
  Serial1.data.insert(Serial1.data.end(),b.begin(),b.end());
}
struct Result {VoltagePacket periodic; m2voltage::Window window; uint32_t median;};
static uint32_t seq=0;
Result sample(unsigned axis,unsigned fault,unsigned volts=81){
  resetServoParser();
  beginStateRead();
  memset(servoVoltage,0,sizeof servoVoltage);
  Serial1.data.clear();Serial1.i=0;
  for(unsigned i=0;i<15;i++){
    if(fault==8)continue;
    if(i!=axis)reply(i,81);
    else if(fault!=6){
      if(fault==7)reply(i,69);
      reply(i,volts,fault);
    }
  }
  parseServoRx();
  collectingStateReplies=false;
  const auto sampleUs=micros();
  StatePacket s{};s.seq=++seq;
  // PERIODIC
  // SURVEY
  auto w=m2voltage::inspect(replyWindow,servoRxMask,pairValid,survey.liveVoltage,
                 servoReplyDetail.badChecksumMask,servoReplyDetail.invalidPositionMask);
  return {voltage,w,servoBusVoltageMv()};
}
void spans();
int main(){
  for(int i=0;i<15;i++)motors[i].id=MOTOR_IDS[i];
  unsigned cases=0;
  for(unsigned axis=0;axis<15;axis++){
    unsigned bit=1u<<axis;
    now=0xffffff00u;
    auto first=sample(axis,0);
    assert(first.periodic.servoMask==32767 && first.window.complete());
    for(uint64_t dt:{10000ull,2000000ull,2000001ull,4294967296ull,4294977296ull}){
      now=uint32_t(0xffffff00ull+dt);
      auto result=sample(axis,6);
      assert(bool(result.periodic.servoMask & bit)==(dt!=2000001));
      assert(result.median==8100 && !result.window.complete() && result.window.observed==(32767^bit));
      if(!axis)printf("missing dt=%llu cache=%u current=%u median_mv=%u\n",(unsigned long long)dt,result.periodic.servoMask,result.window.observed,result.median);
      ++cases;
    }
    for(unsigned f=1;f<=7;f++){
      auto r=sample(axis,f);
      assert(!r.window.complete());
      if(f<=2)assert(r.window.alarm==bit && r.window.deciV[axis]==81);
      if(f==3)assert(r.window.invalid==bit);
      if(f>=4 && f!=6)assert(r.window.ambiguous==bit);
      ++cases;
    }
    for(unsigned v:{0,74,75,86,87,255}){
      auto r=sample(axis,0,v);
      assert(r.window.deciV[axis]==v && r.median==8100);
      assert(r.window.complete()==(v!=0 && v!=255));
      assert(r.window.outside==((v==74 || v==87)?bit:0));
      ++cases;
    }
  }
  now=10000;
  sample(0,0);
  now=20000;
  auto silent=sample(0,8);
  assert(silent.median==0 && !silent.window.observed && !silent.window.complete());
  assert(silent.periodic.servoMask==32767 && !servoRxMask);
  printf("all missing periodic=%u current=%u median_mv=%u\n",
         silent.periodic.servoMask,silent.window.observed,silent.median);
  // Clean reboot of the simulated clock, one good reading, then axis 10
  // silent for 4300s. Only the periodic report is sampled every 100 ticks.
  now=0;
  sample(0,0);
  unsigned recovered=0;
  for(uint64_t tick=1;tick<=430000;++tick){
    const uint64_t dt=tick*10000;
    now=uint32_t(dt);
    auto r=sample(0,6);
    assert(!r.window.complete() && r.window.observed==32766 && r.window.deciV[0]==0);
    if(tick%100)continue;
    const bool published=r.periodic.servoMask & 1;
    assert(published==(tick<=200 || tick==429500 || tick==429600));
    if(tick>200 && published){
      ++recovered;
      printf("periodic stale tick=%u value=%u current_mask=%u\n",
             unsigned(tick),r.periodic.deciV[0],r.window.observed);
    }
  }
  assert(recovered==2);
  spans();
  printf("%u cases\n",cases);
}
"""


def run(folder, sanitize):
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        for name, pin in PINS.items():
            data = (folder / name).read_bytes()
            if hashlib.sha256(data).hexdigest() != pin:
                raise ValueError(name)
            (root / name).write_bytes(data)
        bus = (root / "scs_bus.h").read_text()
        ino = (root / "sketch.ino").read_text()

        def section(text, a, b):
            start = text.index(a)
            return text[start : text.index(b, start)]

        src = (
            PRE
            + section(bus, "static uint16_t servoRxMask", "static void packWordLE")
            + section(bus, "static int16_t hostWord", "static uint16_t satPos")
            + section(bus, "static void applyMotorFb", "static void waitServoReply() {")
            + MAIN.replace(
                "// PERIODIC",
                section(ino, "    VoltagePacket voltage = {};", "    s.workUs ="),
            )
        )
        src = src.replace(
            "// SURVEY",
            section(
                ino, "    retainReplyWindow(s.seq);", "    surveySnapshot = survey;"
            ),
        )
        src += Path(__file__).with_name("m2_voltage_span_test.cpp").read_text()
        (root / "Arduino.h").write_text("#include <stdint.h>\n")
        (root / "test.cpp").write_text(src)
        flags = (
            ["-O1", "-fsanitize=address,undefined", "-fno-sanitize-recover=all"]
            if sanitize
            else ["-O2"]
        )
        subprocess.run(
            [
                "c++",
                "-std=c++17",
                "-I.",
                *flags,
                "-I",
                Path(__file__).resolve().parent,
                "test.cpp",
                "-o",
                "replay",
            ],
            cwd=root,
            check=True,
        )
        subprocess.run([root / "replay"], check=True, timeout=5)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("--sanitize", action="store_true")
    args = parser.parse_args()
    run(args.folder, args.sanitize)
