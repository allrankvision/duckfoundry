#include <cassert>
#include <cstdio>
#include <cstdlib>
#include "m2_local_cycle.h"
using namespace m2local;
// Hold measured joints constant. The only input varied is foot flatness.
int main(){
  for(int run=0;run<2;++run){
    Cycle c;
    Frame f{};
    Entry e;
    Phase phase=Transfer;
    c.tiltLimit=10;
    e.count=2;
    e.feet.height[0]=e.feet.height[1]=71;
    for(auto& p:e.points){
      p.fresh=true;p.g={0,0,-1};
      for(int j=0;j<14;++j)c.slew[j]=c.out[j]=c.start[j]=p.q[j]=motion[0][j];
    }
    unsigned error=0;
    for(int i=0;i<150 && !error;++i){
      f.sample=f.imu=4020000+i*10000;
      e.points[94].imu=f.imu-10000;
      e.feet.flat=e.points[94].flat=run==1 && i>=30;
      error=c.update(phase,f,e,false,0,10000);
      if(!run || i<44)assert(!c.lifted && !c.checks);
      if(c.lifted)break;
    }
    if(!run)assert(error==22 && !c.lifted && c.waitingUs==1200000);
    else assert(!error && c.lifted && c.checks==19 && c.waitingUs==440000);
  }
  // Start and end of a seated relaxation use the same 15-axis capture
  // and only retarget the legs. A failed settle must roll back smoothly.
  Cycle c;
  int16_t start[15]{};
  int target[15]{};
  for(int j=0;j<14;++j)start[j]=target[j]=motion[2006][j];
  start[9]+=48;
  c.begin(0,start,false,1);
  c.enterSeat(10000);
  assert(!c.relax);
  c.begin(0,start,true,1);
  c.enterSeat(10000);
  assert(c.relax && c.adjustingSeat(610000,true));
  c.seatGoal(610000,target);
  assert(target[9]==motion[2006][9]+18);
  assert(!c.adjustingSeat(1210000,true));
  assert(c.adjustingSeat(2010000,false));
  assert(!c.adjustingSeat(3210000,false));
  target[9]=motion[2006][9];
  c.seatGoal(3210000,target);
  assert(target[9]==motion[2006][9]);
  start[9]+=20;
  c.begin(0,start,true,1);
  c.enterSeat(10000);
  assert(!c.relax);
  // A 3 s sample window that is 37 us short on the IMU must not release.
  Entry seated;
  seated.count=2;
  seated.feet.height[0]=seated.feet.height[1]=71;
  seated.feet.flat=true;
  auto& point=seated.points[95];
  point.g={0,0,-1};
  point.fresh=true;
  for(int j=0;j<14;++j)point.q[j]=start[j]=motion[2006][j];
  c.begin(0,start,true,1);c.lowerAt=10000;
  Phase phase=Seated;
  Frame f{};
  f.sample=f.imu=6010000;
  assert(!c.update(phase,f,seated,false,0,10000));
  f.sample+=3000000;f.imu+=2999963;
  assert(!c.update(phase,f,seated,false,37,10000) && phase==Seated);
  f.sample+=10000;f.imu+=10000;
  assert(!c.update(phase,f,seated,false,37,10000) && phase==Releasing);
  // Qualification before the deadline survives fading. A missed
  // deadline or a new disturbance during a late fade stays rejected.
  for(int run=0;run<3;++run){
    int16_t stand[15]{};
    Entry e; e.count=2;e.feet.flat=true;
    e.feet.height[0]=e.feet.height[1]=135;
    auto& pt=e.points[95];pt.fresh=true;pt.g={0,0,-1};
    for(int j=0;j<14;++j){
      stand[j]=pt.q[j]=motion[457][j];
      f.q[j]=tick*stand[j];
    }
    Cycle test;test.begin(0,stand,true,1);phase=Holding;
    uint32_t base=prep+457*20000;
    for(unsigned time=0;time<=13000000 && phase==Holding;time+=10000){
      e.filter.w.z=(time<(run==1?2600000u:2400000u) || (run==2 && time==12580000))?3:0;
      f.sample=f.imu=base+time;
      assert(!test.update(phase,f,e,true,0,10000));
    }
    assert(phase==Descending && test.rejected==(run!=0));
    assert(test.lowerAt-base==(run==1?12800000u:12700000u));
  }
  puts("pre-lift wait: timeout at 1.2 s, recovered input gets 19 checks");
}
