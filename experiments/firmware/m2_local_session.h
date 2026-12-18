#pragma once
#include "m2_local_cycle.h"

namespace m2local {
// Intent alone never changes observed power. No serial, torque or gain access.
struct Session {
  // Bounded commissioning mode, selected before the first sample.
  bool holdOnly=false;
  Entry entry;
  Cycle cycle;
  Phase phase=Idle;
  unsigned error=0,completed=0;
  int16_t hold[15]{};
  bool pending=false, priorOn=false,still=false,settled=false,hasOutput=false;
  uint32_t edge=0,stillAt=0,stillImu=0,now=0,offAt=0,offImu=0;
  bool offStarted=false;
  void fail(unsigned code){
    if(!error)error=code;
    phase=Fault;pending=false;hasOutput=false;
  }
  bool timely(uint32_t use) const {
    return entry.count && use-entry.back(0).sample<=20000 && use-entry.back(0).imu<=20000;
  }
  void compute(const Frame& f,uint32_t begin,bool on,bool stand,bool lower){
    if(error)return;
    if(pending || (stand && lower) || begin-f.sample>20000 || begin-f.imu>20000){
      fail(8);return;
    }
    pending=true;hasOutput=false;
    uint32_t dt=entry.count?f.sample-entry.back(0).sample:0;
    if(entry.count && (dt>20000 && (on || priorOn))){fail(9);return;}
    priorOn=on;now=begin;
    entry.sample(f);
    State state=entry.finish(begin);
    if(entry.error){fail(entry.error);return;}
    const auto& p=entry.back(0);
    if((phase==Starting || phase==Releasing) && begin-edge>=75000){fail(10);return;}
    if(phase==Starting && !stand){fail(11);return;}
    const Feet& feet=entry.feet;
    float speed=entry.filter.w.norm();
    float tilt=atan2f(hypotf(p.g.x,p.g.y),-p.g.z)/rad;
    if(!on){
      if(phase==Releasing){phase=Settling;offStarted=false;}
      if(phase==Settling){
        if(!feet.flat || tilt>12 || speed*rad>1 || fabsf(feet.height[0]-70.9f)>15 ||
          fabsf(feet.height[1]-70.9f)>15){fail(12);return;}
        if(p.fresh && !offStarted){offStarted=true;offAt=f.sample;offImu=f.imu;}
        if(!p.fresh || f.sample-offAt<3000000 || f.imu-offImu<3000000)return;
        if(!holdOnly && cycle.rejected){fail(25);return;}
        if(state==Aligning || state==Settled){++completed;phase=Idle;}
      }else if(phase!=Idle && phase!=Starting){fail(13);return;}
      if(phase==Starting && state!=Waiting && state!=(settled?Settled:Aligning)){fail(14);return;}
      if(phase==Idle && stand && (state==Aligning || state==Settled)){
        settled=state==Settled;phase=Starting;edge=begin;
      }
      memcpy(hold,p.q,sizeof hold);return;
    }
    if(phase==Releasing)return;
    if(phase==Idle || phase==Settling){fail(15);return;}
    if(phase==Starting){
      if(!p.fresh){fail(16);return;}
      phase=Capturing;edge=begin;still=false;
    }
    if(phase==Capturing){
      if(!stand || begin-edge>=300000 || speed*rad>1 || !feet.low(f.q,p.g,V{})){fail(17);return;}
      for(int j=0;j<15;++j)if(abs(hold[j]-p.q[j])>11){fail(18);return;}
      hasOutput=true;
      if(speed>2)still=false;
      if(!p.fresh || speed>2)return;
      if(!still){still=true;stillAt=f.sample;stillImu=f.imu;}
      if(holdOnly){
        if(f.sample-stillAt>=160000 && f.imu-stillImu>=160000){
          phase=Releasing;edge=begin;hasOutput=false;
        }
        return;
      }
      if(f.sample-stillAt<30000 || f.imu-stillImu<30000)return;
      cycle.begin(f.sample,hold,settled && feet.flat,tilt);
      phase=Align;return;
    }
    unsigned code=cycle.update(phase,f,entry,lower,begin-f.sample,dt);
    if(code){fail(code);return;}
    if(phase==Releasing){edge=begin;return;}
    hasOutput=true;
  }
  // Check again immediately before consuming a result. A rejected result
  // cannot be re-used, including across a micros() rollover.
  bool finish(uint32_t use,uint16_t (&raw)[15]){
    if(error)return false;
    if(!pending || use-now>20000 || !timely(use)){fail(19);return false;}
    pending=false;
    if(!hasOutput)return false;
    const int16_t* values=phase==Capturing?hold:cycle.out;
    for(int j=0;j<15;++j)raw[j]=uint16_t(2047-values[j]);
    return true;
  }
};
} // namespace m2local
