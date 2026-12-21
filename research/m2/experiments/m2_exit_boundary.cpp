// Host only. Synthetic phases exercise the real gate, not mechanical dynamics.
#if defined(ARDUINO) || defined(NDEBUG) || !defined(M2_OFFLINE_REPLAY)
#error Offline assertions required
#endif
#include <cassert>
#include <cstdio>
#include "m2_exit_session.h"
using namespace m2exit;
using D=Decision;
namespace l=m2local;
struct Run {
  Gate g;
  l::Session s{};
  Inputs x;
  Intent msg;
  Run(uint32_t t,Bounds b):g(b),x{t,t,t,Stage::Off},msg{1,UINT32_MAX,t-15000}{
    x.localOk=x.link=x.independentStop=x.pathOk=x.energyOk=true;
    s.completed=1;
  }
  void open(unsigned age){
    msg.source=x.now-age;
    assert(g.begin(s,x,&msg)==D::External && g.finish(s,x)==D::External);
  }
  void step(l::Phase phase){
    s.phase=phase;
    x.stage=stageOf(phase);
    x.sample=x.imu=x.now+=10000;
    x.on=phase!=l::Capturing && phase!=l::Settling && phase!=l::Releasing;
  }
  D run(bool packet){
    auto d=g.begin(s,x,packet?&msg:nullptr);
    if(d==D::RejectedOff)s.fail(25); // Emulate low dwell rejection, never success.
    auto end=g.finish(s,x);
    assert(d==end && s.completed==1);
    return d;
  }
};

void boundary(uint32_t t,l::Phase phase,unsigned a,int profile){
  Run r(t,{12000000,16000000,profile!=0});
  r.open(a<=2?14999+a:15000);
  if(a<=2 || a>=8)for(int i=0;i<5;++i){
    r.step(phase);assert(r.run(false)==D::External);
  }
  r.step(phase);
  r.msg.seq=a==3?1:a==4?UINT32_MAX:0;
  r.msg.source=r.x.now-(a==5?25000:a==6?25001:a==7?75000:10000);
  r.x.disarm=a==8;
  r.x.independentStop=profile!=1;
  auto first=r.run(a<8);
  auto cause=r.g.policy.evidence().revoked;
  auto hard=r.g.policy.evidence().hard;
  assert(cause==(a==0?Cause::None:a==8?Cause::Disarm:a<=2||a==9?Cause::Expired:Cause::InvalidIntent));
  if(first==D::StartReturn || first==D::ContinueReturn){
    assert(r.s.cycle.rejected && (r.s.phase==l::Descending || r.s.phase==l::Seated));
    for(unsigned i=0;i<50;i++){
      r.step(r.s.phase);
      ++r.msg.seq;r.msg.source=r.x.sample;
      assert(r.run(true)==D::ContinueReturn && r.s.cycle.rejected);
    }
  }else if(first==D::Trip){
    assert(r.s.error && !r.s.hasOutput);
    r.step(phase);r.x.disarm=false;r.msg={1,0,r.x.sample};
    assert(r.g.begin(r.s,r.x,&r.msg)==D::Trip && !r.s.hasOutput);
  }
  assert(r.g.policy.evidence().revoked==cause && r.g.policy.evidence().hard==hard);
  printf("case %u %u %u %d %u %u %u\n",t,unsigned(stageOf(phase)),a,profile,unsigned(first),unsigned(cause),unsigned(hard));
}

void terminal(uint32_t t,int race){
  Run r(t,{1000000,3030500,true});
  r.open(15000);
  r.step(l::Holding);r.x.link=false;
  assert(r.run(false)==D::StartReturn);
  r.x.link=true;
  r.step(l::Descending);assert(r.run(true)==D::ContinueReturn);
  r.step(l::Seated);assert(r.run(true)==D::ContinueReturn);
  r.step(l::Releasing);assert(r.run(true)==D::VerifyOff);
  for(int i=1;i<300;i++){
    r.step(l::Settling);assert(r.run(true)==D::VerifyOff);
  }
  r.step(l::Settling);
  r.x.lowDwell=true;r.x.offMask=0x7fff;r.x.restoredMask=0x3fff;
  assert(r.g.begin(r.s,r.x,&r.msg)==D::RejectedOff);
  r.s.fail(25);
  r.x.now+=race==1?500:race==2?501:499;
  if(race==3)r.x.independentStop=false;
  if(race==4)--r.x.offMask;
  if(race==5)--r.x.restoredMask;
  if(race==6)r.x.disarm=true;
  auto d=r.g.finish(r.s,r.x);
  assert(r.s.completed==1 && !r.s.hasOutput && r.g.policy.evidence().revoked==Cause::Link);
  printf("final %u %d %u %u\n",t,race,unsigned(d),unsigned(r.g.policy.evidence().hard));
}
int main(){
  const l::Phase phases[]={l::Capturing,l::Rising,l::Holding,l::Descending,l::Seated};
  const uint32_t starts[]={100000u,UINT32_MAX-4999u};
  for(auto t:starts){
    for(auto p:phases)for(unsigned a=0;a<10;++a)for(int b=0;b<3;++b)boundary(t,p,a,b);
    for(int i=0;i<7;++i)terminal(t,i);
  }
}
