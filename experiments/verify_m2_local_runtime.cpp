#include <cstdio>
#include <cstdlib>
#include <cassert>
#include "m2_local_runtime.h"
using namespace m2local;
int main(){
  Frame f{};
  f.healthy=true;
  for(auto& v:f.acc)assert(scanf("%hd",&v)==1);
  for(auto& v:f.gyro)assert(scanf("%hd",&v)==1);
  for(auto& v:f.q)assert(scanf("%f",&v)==1);
  for(int scenario=0;scenario<5;++scenario){
    Runtime r;
    bool powered=false;
    int set=0,undo=0,capture=0,ref=0;
    for(unsigned i=0;i<200;++i){
      f.seq=i;f.sample=i*10000;f.imu=f.sample-5000;
      Intent p{i,f.sample,true,false};
      bool fresh=scenario!=1 || i<90;
      bool clear=scenario!=2 || i<121;
      auto now=f.sample;
      r.sample(f,now,powered,clear,fresh?&p:nullptr);
      uint16_t raw[15]{}; Transaction tx{};
      Action a=r.consume(now+(scenario==3 && i==125?15500:500),powered,tx,raw);
      if(tx.op!=Op::None){
        assert(!powered);
        if(tx.op==Op::SetLive)++set;
        if(tx.op==Op::RestoreAndRead)++undo;
        bool ok=!(scenario==4 && tx.op==Op::ReadLive && tx.channel==3);
        r.reply(now+1200,tx.op,tx.channel,ok,true,tx.kp,tx.kd);
      }
      if(a==Action::CaptureHold){
        assert(!powered && i==113 && set==14);
        for(int j=0;j<15;++j)assert(raw[j]==2047-lrintf(f.q[j]/tick));
        ++capture;powered=true;
      }else if(a==Action::Reference){assert(powered);++ref;}
      else if(a==Action::Trip){powered=false;assert(r.fault());}
      else assert(!powered);
      // Static feedback stops following the reference; no physical motion.
      if(!scenario && i==125){assert(capture==1 && ref==12 && !r.fault());break;}
    }
    if(scenario){
      assert(r.fault() && r.clean() && set==undo);
      assert(capture==(scenario==1 || scenario==4?0:1));
    }
  }
  puts("Raw frame to hold; heartbeat, interlock, late result and gain failure all unload and restore");
}
