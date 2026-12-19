"""Compile the actual staged decoder, boot reads and report schedule against a fake UART."""

import argparse
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory

from m2_boot_settings import REGS, REPORT, SIZE, STARTUP, _settings_complete, decode
from verify_m2_boot_error import HEADER

STUB = r"""
unsigned calls=0, fault=0;
uint32_t micros(){return calls*6000;}
void reply(uint8_t id,uint8_t code,uint8_t value,int len=3,bool bad=false) {
  auto &pkt=Serial1.bytes;
  pkt.insert(pkt.end(),{255,255,id,uint8_t(len),code});
  unsigned sum=id+len+code;
  if (len>=3) { pkt.push_back(value); sum+=value; }
  if (len>=4) { pkt.push_back(1); ++sum; }
  pkt.push_back(uint8_t(uint8_t(~sum)^bad));
}
void readRegister(uint8_t id,uint8_t reg,uint8_t n,bool &seen,unsigned attempts) {
 const uint8_t expected[]={@REGS@};
 assert(n==1);
 seen=false;
 Serial1.bytes.clear();Serial1.pos=0;
 if (!settingsWindow) {
   assert(attempts==2);
   reply(id,0,0);
 } else {
   assert(attempts==1 && id==MOTOR_IDS[calls/20] && reg==expected[(fault==1 || fault==3) ? 0 : calls%20]);
   const unsigned j=calls++%20;
   reply(id,2,reg,4);
   if (fault==1 && j==0) reply(id,2,0,2);
   else if(fault==2 && j==19) reply(id,0,1);
   else if(fault==3 && j==0){reply(id,0,0);reply(id,0,0);}
   else if (fault==4 && j==1) {reply(id,2,0,2);reply(id,8,10);reply(id,0,12);}
   else if (fault==4 && j==2) reply(id,0,40,3,true);
   else if (fault==4 && j==3) reply(55,0,10);
   else if (fault==4 && j==4) {for(int i=0;i<6;i++)reply(id,i==5?2:0,0,2);}
   else if (fault==4 && j==5) reply(id,0,1,4);
   else if (fault==4 && j==6) {}
   else reply(id,0,reg==40?0:reg);
 }
 parseServoRx();
}
static bool pending=false;
static int reportReady,notifyDrops;
int k_sem_count_get(int*){return pending;}
int atomic_get(int *p){return *p;}
void atomic_inc(int *p){++*p;}
namespace MsgPack {template<typename T>using bin_t=std::vector<T>;}
struct {
 bool tryNotify(const char* name,const std::vector<uint8_t>& p,void*,const uint32_t *session){
    assert(!strcmp(name,"duck_boot_settings") && *session==99 && p.size()==216);
    fwrite(p.data(),1,p.size(),stdout);return true;
 }
}Bridge;
"""

MAIN = r"""
int main(int argc,char** argv) {
  fault=unsigned(argv[1][0]-'0');
  captureBootSurvey();
  if (fault==5) surveyBytes[4+16*14+2]=1;
  if (fault==6) bootEvidence[8+14*14+6]=1;
  auto surveyBefore=std::vector<uint8_t>(surveyBytes,surveyBytes+244);
  auto errorBefore=std::vector<uint8_t>(bootEvidence,bootEvidence+218);
  @STARTUP@
  assert(!memcmp(surveyBefore.data(),surveyBytes,244));
  assert(!memcmp(errorBefore.data(),bootEvidence,218));
  assert(settingsReady && !settingsWindow && !servoPdMask && !servoRxMask);
  assert(calls==(fault==1 || fault==3?2:fault==2?20:fault>=5?0:300));
  struct {unsigned session,off;} trace;
  for (unsigned mode=0;mode<6;++mode) {
    const bool bootReportEligible=mode!=1, rawEveryTick=mode==2, reportEdge=mode==3;
    trace={1,mode==4?0u:1u};
    pending=mode==5;
    const uint32_t reportSession=99;
    for(unsigned reports=0;reports<500;++reports) {
      const uint32_t bootReportSeq=reports;
      @REPORT@
    }
  }
}
"""


def verify(folder: Path):
    bus = (folder / "scs_bus.h").read_text()
    ino = (folder / "sketch.ino").read_text()
    assert ino.count(REPORT) == 1
    assert (
        ino.index("  captureBootSurvey();")
        < ino.index("  captureBootSettings();")
        < ino.index("  uint32_t deadline = micros(), previous = deadline")
    )
    assert ino.index("    if (!accepted) {") < ino.index(REPORT)
    src = (
        HEADER
        + bus[
            bus.index("static uint16_t servoRxMask") : bus.index(
                "static int motorIndexById"
            )
        ]
        + "int motorIndexById(uint8_t id){return 0;}\nvoid applyMotorFb(int,int,int,int){servoRxMask|=2;}\n"
        + bus[
            bus.index("static int16_t hostWord") : bus.index("static uint16_t satPos")
        ]
        + bus[
            bus.index("static uint8_t bootEvidence[") : bus.index(
                "static void waitServoReply() {"
            )
        ]
        + STUB.replace("@REGS@", ",".join(map(str, REGS)))
        + bus[
            bus.index("static bool readServoByte(") : bus.index(
                "static bool pingServo("
            )
        ]
        + ino[
            ino.index("static uint8_t surveyBytes[") : ino.index(
                "static void controlTask(void*, void*, void*) {"
            )
        ]
        + MAIN.replace("@REPORT@", REPORT).replace("@STARTUP@", STARTUP)
    )
    with TemporaryDirectory() as tmp:
        root = Path(tmp)
        (root / "Arduino.h").write_text("#include <stdint.h>\n")
        (root / "mock.cpp").write_text(src)
        exe = root / "mock"
        subprocess.run(
            [
                "c++",
                "-std=c++17",
                "-I" + tmp,
                "-I" + str(folder),
                str(root / "mock.cpp"),
                "-o",
                str(exe),
            ],
            check=True,
        )
        for mode in range(7):
            raw = subprocess.check_output([exe, str(mode)])
            assert len(raw) == 15 * SIZE
            parts = [raw[i : i + SIZE] for i in range(0, len(raw), SIZE)]
            assert _settings_complete(parts)
            records = [decode(p) for p in parts]
            assert [x["report_seq"] for x in records] == list(range(104, 385, 20))
            for x in records:
                w = x["windows"]
                if mode == 0:
                    assert [a["byte"] for a in w] == [0, *REGS[1:-1], 0]
                elif mode == 4:
                    assert [r["header"] for r in w[1]["replies"]] == [2, 8, 0]
                    assert w[2]["checksum_error"] and w[3]["unexpected"]
                    assert w[4]["overflow_short"] and w[4]["overflow_header_or"] == 2
                    assert w[5]["unexpected"] and w[6]["count"] == 0
                    assert all(a["byte"] is None for a in w[1:7])
                else:
                    assert all(a["byte"] is None for a in w)
    print("DQJ1: 7 boot cases, 21000 schedule slots, isolated DQB1/DQE1 data")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("sketch", type=Path)
    verify(parser.parse_args().sketch)
