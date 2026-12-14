"""Compile and exercise the staged MCU parser with synthetic serial replies."""
import argparse
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory

from m2_status_survey import LATCH

def verify(sketch):
    bus = (sketch/'scs_bus.h').read_text()
    # The optional boot capture sits immediately ahead of the shared parser.
    start = ('static uint8_t bootEvidence[' if 'static uint8_t bootEvidence[' in bus
             else 'static void parseServoRx() {')
    with TemporaryDirectory() as tmp:
        root = Path(tmp)
        (root/'Arduino.h').write_text('#include <stdint.h>\n')
        src = root/'test.cpp'
        src.write_text('''
#include <cassert>
#include <vector>
#include <cstddef>
#include <cstdint>
#include <cstring>
#include "duck_config.h"
#include "protocol.h"
struct { uint32_t seq; } s;
struct SimUart {
  std::vector<uint8_t> bytes;
  unsigned pos=0;
  int available() { return pos < bytes.size(); }
  uint8_t read() { return bytes[pos++]; }
} Serial1;
''' + bus[bus.index('static uint16_t servoRxMask'):bus.index('static int motorIndexById')] + '''
int motorIndexById(uint8_t id) { return id==11 ? 1 : -1; }
void applyMotorFb(int, int, int, int) { servoRxMask |= 2; }
''' + bus[bus.index('static int16_t hostWord'):bus.index('static int32_t hostVelSignMag')]+
        bus[bus.index('static int32_t hostVelSignMag'):bus.index('\n}',bus.index('static int32_t hostVelSignMag'))+2]+
        bus[bus.index(start):bus.index('static void waitServoReply() {')] + '''
void sample(uint8_t error, uint8_t status, bool corrupt=false, bool shortReply=false, uint8_t duty=48) {
  beginStateRead(); ++s.seq;
  std::vector<uint8_t> pkt{255,255,11,12,error,0,8,0,0,duty,4,79,29,0,status};
  if (shortReply) { pkt.resize(12); pkt[3]=9; }
  uint8_t c=0;
  for (unsigned i=2; i<pkt.size(); ++i) c += pkt[i];
  pkt.push_back(uint8_t(~c)^corrupt);
  Serial1.bytes=pkt; Serial1.pos=0;
  parseServoRx();
''' + LATCH + '''
}
int main() {
  sample(0,0);
  assert(pairValid==2 && !abnormalStateReply && servoRxMask==2);
  assert(survey.liveVoltage[1]==79 && survey.liveTemp[1]==29);
  sample(2,0,false,false,51);
  assert(survey.alarmValid==2 && survey.previousValid==2 && survey.version==2);
  assert(survey.alarmDuty[1]==1075 && survey.previousDuty[1]==1072);
  assert(survey.alarmDuty[0]==0xffff && survey.previousDuty[0]==0xffff);
  assert(survey.error[1]==2 && survey.status[1]==0 && abnormalStateReply);
  sample(0,2);
  assert(survey.error[1]==0 && survey.status[1]==2 && servoReplyDetail.error[1]==2 && abnormalStateReply);
  sample(2,2);
  assert(survey.alarms==3 && survey.mismatch==2 && survey.lastSeq==4);
  sample(0,0);
  assert(survey.alarms==3 && !abnormalStateReply && survey.lastSeq==4 && !servoReplyDetail.error[1]);
  sample(0,2,true);
  assert(!pairValid && !servoRxMask && servoReplyDetail.badChecksumMask==2);
  sample(0,2);
  assert(survey.previousValid==0 && survey.previousDuty[1]==0xffff);
  ++s.seq;
  sample(2,0);
  assert(survey.previousValid==0 && survey.previousDuty[1]==0xffff);
  sample(0,0,false,true);
  assert(!pairValid && !servoRxMask && servoReplyDetail.unexpectedLengthMask==2);
}
''')
        subprocess.run(['c++','-std=c++17','-I'+tmp,'-I'+str(sketch),str(src),'-o',str(root/'test')],check=True)
        subprocess.run([root/'test'],check=True)
        print('PASS: normal, ERROR, register 65, both, cleared, bad checksum, missing prior, seq gap, PWM and short frame')

if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('sketch',type=Path)
    verify(parser.parse_args().sketch)
