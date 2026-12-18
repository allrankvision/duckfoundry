#pragma once
#include "m2_local_session.h"

namespace m2local {
// Abstract handoff only. Bus writes, supervised environment and gain readback
// must be independently supplied by the device's torque supervisor.
enum class Action { Off, CaptureHold, Reference, Unload, Trip };
struct Intent {
  uint32_t seq,source;
  bool stand,lower;
};
struct Supervisor {
  Session session;
  Intent last{};
  bool seen=false;
  uint32_t received=0;
  unsigned restored=0;
  void trip(unsigned code){session.fail(code);}
  bool watchdog(uint32_t now){
    if(session.error)return false;
    if(session.phase==Idle)return true;
    if(!seen || now-received>=75000 || now-last.source>=75000 ||
       !session.entry.count || now-session.entry.back(0).sample>=75000){
      trip(30);return false;
    }
    return true;
  }
  void sample(const Frame& f,uint32_t begin,bool on,bool ready,bool restoredGains,
              bool interlock,const Intent* pulse){
    if(!watchdog(begin))return;
    if(!interlock || (on && !ready && session.phase!=Releasing) || (ready && restoredGains)){trip(31);return;}
    if(pulse){
      if((seen && int32_t(pulse->seq-last.seq)<=0) || begin-pulse->source>=75000 ||
         (pulse->stand && pulse->lower)){trip(32);return;}
      received=begin; last=*pulse;seen=true;
    }
    bool start=pulse && pulse->stand && ready && session.phase==Idle;
    if(start && (session.completed!=restored || session.completed>=5)){trip(33);return;}
    if(!on && session.phase==Idle && restoredGains)restored=session.completed;
    bool capture=session.phase==Starting || session.phase==Capturing;
    if(capture && !ready){trip(34);return;}
    session.compute(f,begin,on,start || (capture && last.stand),
        (session.phase==Holding && last.lower));
  }
  Action consume(uint32_t now,uint16_t (&raw)[15]){
    if(!watchdog(now))return Action::Trip;
    if(session.finish(now,raw))return Action::Reference;
    if(session.error)return Action::Trip;
    if(session.phase==Starting){
      // Clear any previous command by capturing the latest unpowered pose.
      if(session.entry.result!=Aligning && session.entry.result!=Settled)return Action::Off;
      for(int j=0;j<15;++j)raw[j]=uint16_t(2047-session.hold[j]);
      return Action::CaptureHold;
    }
    if(session.phase==Releasing)return Action::Unload;
    return Action::Off;
  }
};
} // namespace m2local
