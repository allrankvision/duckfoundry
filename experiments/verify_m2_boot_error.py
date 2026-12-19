"""Compare two actual boot parsers on a fake UART. Entirely offline."""

import argparse
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory

from m2_boot_error import SIZE, decode
from m2_boot_survey import decode as boot_values

HEADER = r"""
#include <cassert>
#include <vector>
#include <cstddef>
#include <cstdint>
#include <cstdio>
#include <cstring>
#include "duck_config.h"
#include "protocol.h"
#define ATOMIC_INIT(x) x
using atomic_t=int;
static void atomic_set(int* p,int value){ *p=value; }
struct SimUart {
 std::vector<uint8_t> bytes;
 unsigned pos=0;
 int available(){return pos<bytes.size();}
 uint8_t read(){return bytes[pos++];}
} Serial1;
"""

FAKE = r"""
unsigned calls = 0;
void reply(uint8_t id,uint8_t code,uint8_t value,int len=3,bool bad=false) {
  auto &pkt=Serial1.bytes;
  if (calls%2) pkt.push_back(255);
  pkt.insert(pkt.end(),{255,255,id,uint8_t(len),code});
  unsigned sum=id+len+code;
  if (len>=3) { pkt.push_back(value); sum+=value; }
  if (len>=4) { pkt.push_back(1); ++sum; }
  pkt.push_back(uint8_t(~sum)^bad);
}
void readRegister(uint8_t id,uint8_t reg,uint8_t n,bool &seen,unsigned attempts) {
 assert(n==1 && attempts==2);
 ++calls;
 seen=false;
 Serial1.bytes.clear(); Serial1.pos=0;
 // Every read receives a checksummed echo, including timeouts.
 reply(id,2,reg,4);
 if (reg==40) {
    switch(id) {
    case 10: break; // echo only
    case 11: reply(11,2,0);break;
    case 12: reply(12,3,0);reply(12,0,0);break;
    case 13: reply(13,0,0);reply(13,2,0);break;
    case 14: reply(14,2,0,2);break;
    case 20: reply(20,2,0,3,true);break;
    case 21: reply(22,2,0);break;
    case 22: reply(22,0,1);break;
    case 23: reply(23,0,0);reply(23,0,0);break;
    default: reply(id,0,0);
    }
 } else if(reg==65 && id==24) reply(id,0,2);
 else if(reg==65 && id==30) reply(id,2,2);
 else if(id==31 && reg==14) reply(id,8,84);
 else if(id==31 && reg==15) reply(id,2,72);
 else if(id==32 && reg==18){reply(id,2,0,2);reply(id,0,52);}
 else if(id==33 && reg==65){reply(id,0,0,2);}
 else reply(id,0,reg);
 parseServoRx();
}
"""
MAIN = r"""
int main(){
  captureBootSurvey();
  assert(surveyReady==1);
  // Six early exits. Other axes retain all 14 windows.
  assert(calls==15+9*13);
  fwrite(surveyBytes,1,sizeof(surveyBytes),stdout);
#ifdef WITH_DQE
  assert(!observingBoot);
  auto expected=std::vector<uint8_t>(bootEvidence,bootEvidence+218);
  uint8_t unused=0;
  assert(!readServoByte(11,40,unused,2));
  assert(!memcmp(expected.data(),bootEvidence,218));
  fwrite(bootEvidence,1,218,stdout);
#endif
}
"""


def sample(path: Path):
    bus = (path / "scs_bus.h").read_text()
    sketch = (path / "sketch.ino").read_text()
    first = bus.index("static void parseServoRx() {")
    extra = "static uint8_t bootEvidence[" in bus
    if extra:
        first = bus.index("static uint8_t bootEvidence[")
    src = (
        HEADER
        + bus[
            bus.index("static uint16_t servoRxMask") : bus.index(
                "static int motorIndexById"
            )
        ]
        + "int motorIndexById(uint8_t id){return id==11?1:-1;}\n"
        "void applyMotorFb(int,int,int,int){servoRxMask|=2;}\n"
        + bus[
            bus.index("static int16_t hostWord") : bus.index(
                "\n}", bus.index("static int32_t hostVelSignMag")
            )
            + 2
        ]
        + bus[first : bus.index("static void waitServoReply() {")]
        + FAKE
        + bus[
            bus.index("static bool readServoByte(") : bus.index(
                "static bool pingServo("
            )
        ]
        + sketch[
            sketch.index("static uint8_t surveyBytes[") : sketch.index(
                "static void controlTask(void*, void*, void*) {"
            )
        ]
        + MAIN
    )
    with TemporaryDirectory() as folder:
        root = Path(folder)
        (root / "Arduino.h").write_text("#include <stdint.h>\n")
        (root / "boot.cpp").write_text(src)
        subprocess.run(
            [
                "c++",
                "-std=c++17",
                *(["-DWITH_DQE"] if extra else []),
                "-I" + folder,
                "-I" + str(path),
                str(root / "boot.cpp"),
                "-o",
                str(root / "mock"),
            ],
            check=True,
        )
        return subprocess.check_output([root / "mock"])


def verify(base, overlay):
    old, new = sample(base), sample(overlay)
    assert len(old) == 244 and len(new) == 244 + SIZE and new[:244] == old
    values = boot_values(old)
    axes = decode(new[244:])["axes"]
    for m in (10, 20, 21):
        assert axes[m]["error_or"] is None and values[m]["torque"] is None
    assert values[11]["torque"] is None and axes[11]["first_error"] == 2
    assert (
        values[12]["torque"] == 0
        and axes[12]["clean_after_error"]
        and axes[12]["error_or"] == 3
    )
    assert (
        values[13]["torque"] == 0
        and axes[13]["error_after_clean"]
        and axes[13]["first_error"] == 2
    )
    assert (
        values[14]["torque"] is None
        and axes[14]["short_error_or"] == 2
        and axes[14]["error_or"] is None
    )
    assert values[22]["torque"] == 1 and axes[22]["attempted"] == [40]
    assert axes[23]["duplicate"] and axes[23]["error_or"] == 0
    assert (
        values[24]["status"] == 2
        and axes[24]["error_or"] == 0
        and axes[24]["status_data_or"] == 2
    )
    assert (
        values[30]["status"] is None
        and axes[30]["error_or"] == axes[30]["status_data_or"] == 2
    )
    assert (
        axes[31]["error_windows"] == [14, 15] and axes[31]["first_error_window"] == 14
    )
    assert axes[31]["first_error"] == 8 and axes[31]["error_or"] == 10
    assert axes[32]["short_windows"] == [18] and axes[32]["error_or"] == 0
    assert axes[33]["short_error_or"] == 0 and axes[33]["status_data_or"] is None
    assert axes[34]["error_or"] == 0 and axes[34]["short_error_or"] is None
    print(
        "PASS 15 axes, 132 read windows, unchanged DQB1, DQE1 disambiguation and freeze"
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("base", type=Path)
    parser.add_argument("overlay", type=Path)
    args = parser.parse_args()
    verify(args.base, args.overlay)
