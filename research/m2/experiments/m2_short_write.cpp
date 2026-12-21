// No physical port, no packet output. Assertions are part of the experiment.
#if !defined(M2_OFFLINE_REPLAY) || defined(ARDUINO) || defined(NDEBUG)
#error host replay only
#endif
#include <algorithm>
#include <array>
#include <cassert>
#include <cstdio>
#include <numeric>
#include <vector>
#include "measured_seat_rise.h"
#include "config.inc"

using Frame = std::vector<uint8_t>;
struct {
  Frame frame;
  void write(const uint8_t *p, size_t n) {
    assert(frame.empty());
    frame.assign(p, p+n);
  }
  Frame capture(void (*fn)()) {
    frame.clear();
    fn();
    return frame;
  }
} Serial1;
struct Motor { uint8_t id; uint16_t desPos; } motors[15];
#include "encoders.inc"

// Historical SYNC adapted for this memory-only fixture.
static void shortGoal() {
  static_assert(ADDR_GOAL_POS == 42, "Expected HD-1910 goal position");
  constexpr uint8_t width = 2;
  constexpr uint8_t stride = 1 + width;
  uint8_t sync[2 + NUM_MOTORS * stride];
  sync[0] = ADDR_GOAL_POS;
  sync[1] = width;
  for (uint8_t i = 0; i < NUM_MOTORS; i++) {
    motors[i].desPos = satPos(motors[i].desPos);
    uint8_t *axis = sync + 2 + i * stride;
    axis[0] = motors[i].id;
    packWordLE(axis + 1, motors[i].desPos);
  }
  scsWriteBuf(0xFE, 0x83, sync, sizeof(sync));
}

// Preserve the rt02 write to 44..45. Do not touch 46..47.
static void positionCurrent() {
  constexpr uint8_t width = 4;
  uint8_t sync[2 + NUM_MOTORS * (1 + width)] = {ADDR_GOAL_POS, width};
  for (auto& m : motors) m.desPos = satPos(m.desPos);
  for (int i=0;i<NUM_MOTORS;++i) {
    auto axis = sync + 2 + i * (1 + width);
    axis[0] = motors[i].id;
    packWordLE(axis+1, motors[i].desPos);
    packWordLE(axis+3, 0);
  }
  scsWriteBuf(0xFE, 0x83, sync, sizeof(sync));
}

constexpr uint8_t ids[] = {10,11,12,13,14,20,21,22,23,24,30,31,32,33,34};
using State = std::array<std::array<uint8_t,6>,15>; // registers 42..47
bool header(const Frame& f, size_t n, int op, int addr, int width) {
  return f.size()==n && f[0]==255 && f[1]==255 && f[2]==254 && f[3]==n-4 &&
    f[4]==op && f[5]==addr && f[6]==width &&
    std::accumulate(f.begin()+2,f.end(),0)%256==255;
}
bool applyGoal(const Frame& f, int width, State& state) {
  if ((width!=6 && width!=4 && width!=2) || !header(f,8+15*(1+width),131,42,width)) return false;
  for (int i=0;i<15;++i)
    if (f[7+i*(width+1)]!=ids[i]) return false;
  for (int i=0;i<15;++i)
    std::copy_n(f.begin()+8+i*(width+1),width,state[i].begin());
  return true;
}
// -1 denotes missing evidence. A zero history is only a model assumption.
// The 56..65 response cannot establish any of these four bytes.
using Evidence = std::array<std::array<int,4>,15>;
bool eligible(const Evidence& e) {
  for (auto& axis:e) for (int x:axis) if (x!=0) return false;
  return true;
}
int corruptions(const Frame& f, int width) {
  State s{};
  int n=0;
  for (size_t j=0;j<f.size();++j) {
    assert(!applyGoal(Frame(f.begin(),f.begin()+j),width,s));
    ++n;
    for (int bit=0;bit<8;++bit) {
      auto bad=f;
      bad[j]^=1<<bit;
      assert(!applyGoal(bad,width,s));
      ++n;
    }
  }
  for (int i=0;i<15;++i) {
    auto duplicate=f;
    duplicate[7+i*(width+1)]=ids[(i+1)%15];
    duplicate.back()=255-std::accumulate(duplicate.begin()+2,duplicate.end()-1,0)%256;
    assert(!applyGoal(duplicate,width,s));
    ++n;
  }
  return n;
}
struct FourByte {
  int cleared=0, residual=0, rejected=0, missed=0;
};
int residuals(const Frame& a, const Frame& b, const Frame& c, FourByte& four) {
  int count=0;
  Evidence e{};
  assert(eligible(e));
  for (int i=0;i<15;++i) for (int j=0;j<4;++j) {
    e[i][j]=-1;
    assert(!eligible(e));
    for (int x=1;x<=255;++x) {
      e[i][j]=x;
      assert(!eligible(e));
      State old{}, candidate{}, middle{};
      old[i][j+2]=candidate[i][j+2]=middle[i][j+2]=x;
      assert(applyGoal(a,6,old) && applyGoal(b,2,candidate) && applyGoal(c,4,middle));
      assert(old[i][j+2]==0 && candidate[i][j+2]==x);
      if (j<2) {
        assert(middle==old);
        ++four.cleared;
      } else {
        assert(middle==candidate);
        ++four.residual;
      }
      candidate[i][j+2]=0;
      assert(old==candidate);
      ++count;
    }
    e[i][j]=0;
  }
  return count;
}
// One axis misses a full initialization, or its register changes afterwards.
// The next write is received by all axes. No assumption of an ACK.
void missedInit(const Frame& a, const Frame& b, const Frame& c, FourByte& four) {
  State reference{};
  assert(applyGoal(a,6,reference));
  for (int i=0;i<15;++i) for (int speed:{0,1}) {
    State two=reference;
    packWordLE(two[i].data()+2,308);
    packWordLE(two[i].data()+4,speed);
    State middle=two;
    assert(applyGoal(b,2,two) && two!=reference);
    assert(applyGoal(c,4,middle) && (middle==reference)==(speed==0));
    assert(applyGoal(a,6,two) && applyGoal(a,6,middle));
    assert(two==reference && middle==reference);
    ++four.missed;
  }
}
int main() {
  static_assert(SERVO_BAUD==1000000 && NUM_MOTORS==15);
  MeasuredSeatRise rise;
  using Result=MeasuredSeatRise::Result;
  assert(rise.begin(seatRaw,0)==Result::ok);
  int ticks=0, different=0, rejected=0;
  State old{}, candidate{}, middle{};
  FourByte four;
  for (;;++ticks) {
    auto status=rise.advance(rise.output,0,ticks*10000u);
    if (status==Result::finished) break;
    assert(status==Result::ok);
    for (int i=0;i<15;++i) motors[i]={MOTOR_IDS[i],rise.output[i]};
    auto a=Serial1.capture(syncWriteGoalsFromDesPos);
    auto r=Serial1.capture(readAllState);
    for (int i=0;i<15;++i) motors[i]={MOTOR_IDS[i],rise.output[i]};
    auto b=Serial1.capture(shortGoal);
    assert(r==Serial1.capture(readAllState) && header(r,23,130,56,10));
    for (int i=0;i<15;++i) motors[i]={MOTOR_IDS[i],rise.output[i]};
    auto c=Serial1.capture(positionCurrent);
    assert(r==Serial1.capture(readAllState));
    assert(std::equal(ids,ids+15,r.begin()+7));
    assert(applyGoal(a,6,old) && applyGoal(b,2,candidate));
    assert(applyGoal(c,4,middle) && old==candidate && old==middle);
    for (int i=0;i<15;++i) {
      assert(old[i][0]+256*old[i][1]==rise.output[i]);
      for (int j=2;j<6;++j) assert(old[i][j]==0);
    }
    if (!ticks) {
      different=residuals(a,b,c,four);
      missedInit(a,b,c,four);
      four.rejected=corruptions(c,4);
      rejected=corruptions(a,6)+corruptions(b,2);
    }
  }
  assert(ticks==2*int(sizeof(referenceTicks)/sizeof(referenceTicks[0])));
  printf(R"({"ticks":%d,"axis_pairs":%d,"nonzero_mismatches":%d,"missing_rejected":60,"bad_frames_rejected":%d,"goal_bytes":[113,53],"read_request_bytes":23,"reply_bytes_modeled":240,)"
         R"("four":{"bytes":83,"cleared":%d,"residual":%d,"rejected":%d,"missed_cases":%d}})",
         ticks,15*ticks,different,rejected,four.cleared,four.residual,four.rejected,four.missed);
}
