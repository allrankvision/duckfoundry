// Only run with RAM servo fixtures. No motor path, no recorded command payloads.
#ifndef M2_OFFLINE_REPLAY
#error Host only
#endif
#include "m2_test_servo_bus.h"
#include <iostream>

struct Session {
  MeasuredSeatSession task;
  uint32_t last=0;
  float fields[15]={2,0,1,0,0,1};
  bool prior;
  explicit Session(bool check):prior(check) {resetBus(posture_candidate::seatRaw);}
  void step(uint32_t now,bool pulse,uint32_t source){
    // Healthy synthetic sensors. Preserve sketch rejection of stale packets.
    // The comparison variant checks the existing basis BEFORE replacing it.
    if(pulse && uint32_t(now-source)>=75000u) task.fail(10);
    else if(prior && task.active() && uint32_t(now-last)>=75000u)
      task.service(false,true,0,now);
    else {
      if(pulse){
        assert(task.pulse(POSTURE_CYCLE,fields,source));
        last=source;
      }
      task.service(pulse,true,0,now);
    }
    if(task.active())task.send();
    setTorqueEnable(task.active());
  }
  void hold(uint32_t first) {
    for(unsigned i=1600;i>0;--i){
      auto now=first-i*10000u;
      step(now,true,now);
      assert(!task.fault());
    }
    assert(powered && task.postureStatus()==2);
  }
  void verifyFault(uint32_t now) {
    assert(!task.active() && !powered && task.fault());
    assert(!task.pulse(POSTURE_CYCLE,fields,now));
    for(unsigned i=1;i<=14;++i)task.service(false,false,0,now+i*10000u);
    assert(!task.recovering() && task.fault() && !powered);
    for(auto g:gains)assert(g==5);
  }
};

int main(){
  uint32_t first,n,guarded;
  while(std::cin>>first>>n>>guarded){
    Session s(guarded);
    s.hold(first);
    s.step(first,true,first);
    assert(s.task.active());
    unsigned failed=0,code=0,age=0,renewed=0;
    for(unsigned i=1;i<=n;++i){
      uint32_t now,got,src;
      if(!(std::cin>>now>>got>>src))return 2;
      if(failed)continue;
      const auto old=now-s.last;
      s.step(now,got,src);
      if(s.task.fault()){
        failed=i;code=s.task.lastFailure>>8;age=old;
        s.verifyFault(now);
      }else if(got && old>=75000u)++renewed;
    }
    std::cout<<failed<<" "<<code<<" "<<age<<" "<<renewed<<"\n";
  }
}
