// Deterministic transition faults on a real, unloaded IMU and encoder sample.
#include <stdio.h>
#include <stdlib.h>
#include <assert.h>
#include "m2_local_supervisor.h"
using namespace m2local;
static Frame original;
static Frame frame(unsigned i) {
  Frame f=original;
  f.seq=0xffffffc0u+i;f.sample=0xfff80000u+10000*i;f.imu=f.sample-5000;
  return f;
}
static bool step(Session& s,Frame f,bool on,bool stand=true,uint32_t work=100){
  uint16_t raw[15];
  for(auto& x:raw)x=6000;
  s.compute(f,f.sample,on,stand,false);
  bool ready=s.finish(f.sample+work,raw);
  if(!ready)for(auto x:raw)assert(x==6000);
  return ready;
}
int main(){
  original.healthy=true;
  for(auto& x:original.acc)assert(scanf("%hd",&x)==1);
  for(auto& x:original.gyro)assert(scanf("%hd",&x)==1);
  for(auto& x:original.q)assert(scanf("%f",&x)==1);
  Session base;
  for(unsigned i=0;i<75;++i)assert(!step(base,frame(i),false,false));
  assert(base.phase==Idle && base.entry.result==Aligning);
  Session armed=base;
  assert(!step(armed,frame(75),false) && armed.phase==Starting);
  for(int k=0;k<10;++k){
    Session s=armed;
    Frame f=frame(76);
    switch(k){
      case 0:s=base;step(s,frame(75),true);break;
      case 1:step(s,f,true,false);break;
      case 2:f.q[1]+=12*tick;step(s,f,true);break;
      case 3:step(s,f,true,true,15001);break;
      case 4:f.healthy=false;step(s,f,true);break;
      case 5:f.seq++;step(s,f,true);break;
      case 6:for(unsigned i=76;i<84;++i)step(s,frame(i),false);break;
      case 7:f.imu=frame(75).imu;step(s,f,true);break;
      case 8:step(s,f,true);step(s,frame(77),false);break;
      case 9:step(s,f,true);f=frame(77);f.sample+=10001;f.imu=f.sample;step(s,f,true);break;
    }
    assert(s.error && s.phase==Fault);
    unsigned code=s.error;
    assert(!step(s,frame(84),false,false) && s.error==code);
  }
  for(unsigned i=76;i<95;++i)assert(step(armed,frame(i),true));
  assert(armed.phase==Align);
  Frame moved=frame(95);moved.q[0]+=5;
  assert(!step(armed,moved,true) && armed.error==21);
  Supervisor supervisor;
  uint16_t result[15]{};
  for(unsigned i=0;i<76;++i){
    Frame a=frame(i);
    Intent pulse{a.seq,a.sample,i==75,false};
    supervisor.sample(a,a.sample,false,i==75,i!=75,true,&pulse);
    Action act=supervisor.consume(a.sample+100,result);
    assert(act==(i==75?Action::CaptureHold:Action::Off));
  }
  for(int k=0;k<7;++k){
    auto guard=supervisor;
    Frame a=frame(76);
    Intent pulse{a.seq,a.sample,true,false};
    if(k==0)pulse.source-=75000;
    if(k==1)pulse.seq--;
    if(k==2)pulse.lower=true;
    if(k==3)assert(!guard.watchdog(frame(75).sample+75000));
    guard.sample(a,a.sample,true,k!=4,false,k!=5,&pulse);
    assert(guard.consume(a.sample+(k==6?15001:100),result)==Action::Trip);
  }
  puts("11 session + 7 supervisor faults; capture and wrap OK");
}
