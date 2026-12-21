// Offline policy evidence only. No trajectory or actuator interface.
#if defined(ARDUINO) || defined(NDEBUG) || !defined(M2_OFFLINE_REPLAY)
#error Offline assertions required
#endif
#include "m2_exit_policy.h"
#include <cassert>
#include <cstdio>
using namespace m2exit;

enum Scenario { Gap, Expiry, LinkDown, Rising, NoStop, Disarm, LostPath,
                StalledOwner, BlockedCommit, Unconfirmed };

void replay(uint32_t start, Scenario scenario) {
  Policy p({12000000,16000000,true}); // hypothetical commissioned fixture
  Inputs x{start,start,start,Stage::Off};
  x.localOk=x.link=x.independentStop=x.energyOk=x.pathOk=true;
  assert(p.open(x,{1,1,start},true));
  assert(p.commit(x)==Decision::External);
  auto frame=[&](unsigned us,Stage stage,bool on=true){
    x.now=x.imu=x.sample=start+us;
    x.stage=stage;
    x.on=on;
  };
  unsigned terminalAt=0;
  auto run=[&](const Intent* request=nullptr){
    Decision d=p.tick(x,request);
    assert(p.commit(x)==d);
    if(!terminalAt && (d==Decision::RejectedOff || d==Decision::Trip))
      terminalAt=x.now-start;
    return d;
  };
  // An absent update is distinct from a skipped sequence number.
  for(unsigned us=10000;us<=60000;us+=10000){
    frame(us,scenario==Rising?Stage::Rise:Stage::Stand);
    assert(run()==Decision::External);
  }
  bool blocked=scenario==StalledOwner || scenario==BlockedCommit;
  if(blocked){
    if(scenario==BlockedCommit){
      frame(70000,Stage::Stand);
      assert(p.tick(x)==Decision::External);
    }
    // Observer time advances. No method on the stopped owner is serviced.
    assert(!p.remaining(start+150000) && p.decision()==Decision::External);
  }else if(scenario==Gap){
    frame(74999,Stage::Stand);
    Intent next{1,2,x.now};
    assert(run(&next)==Decision::External);
  }else{
    bool explicitEvent=scenario==LinkDown || scenario==Disarm;
    frame(explicitEvent?70000:75000,scenario==Rising?Stage::Rise:Stage::Stand);
    x.link=scenario!=LinkDown;
    x.disarm=scenario==Disarm;
    x.independentStop=scenario!=NoStop;
    x.pathOk=scenario!=LostPath;
    Intent late{1,2,x.now};
    auto d=run(&late);
    if(scenario==Expiry || scenario==LinkDown || scenario==Unconfirmed){
      assert(d==Decision::StartReturn);
      x.link=true;
      // Prescribed phase inputs, not proof that a physical seat is reachable.
      const uint32_t at=x.now-start;
      for(unsigned i=1;i<=306;++i){
        Stage stage=i<=2?Stage::Down:i<=4?Stage::Seat:i==5?Stage::Release:Stage::Check;
        frame(at+i*10000,stage,i<=4);
        x.lowDwell=i>=305;
        x.offMask=scenario==Unconfirmed?0x7ffe:0x7fff;
        x.restoredMask=0x3fff;
        Intent replacement{1,2,x.now};
        d=run(&replacement);
        if(i<=4)assert(d==Decision::ContinueReturn);
        else if(i<305)assert(d==Decision::VerifyOff);
        else assert(d==(scenario==Unconfirmed?Decision::Trip:Decision::RejectedOff));
      }
    }else assert(d==Decision::Trip);
  }
  const auto& e=p.evidence();
  printf("%u %u %u %u %u %u %u %u %u %u %u %u\n",start,unsigned(scenario),
         unsigned(e.revoked),unsigned(e.hard),unsigned(e.stage),
         e.revoked==Cause::None?0:e.at-start,e.lastSeq,e.sourceAge,
         unsigned(p.decision()),x.now-start,blocked?150000:x.now-start,terminalAt);
}
int main(){
  for(unsigned i=0;i<=Unconfirmed;++i){
    replay(0,Scenario(i));
    replay(UINT32_MAX-72000,Scenario(i));
  }
}
