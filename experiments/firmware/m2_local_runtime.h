#pragma once
#include "m2_local_gains.h"

namespace m2local {
// For a single 100 Hz task. The caller supplies independently verified health,
// clearance and physical power state. There is no serial or motion I/O here.
class Runtime {
  Supervisor guard_;
  Gains gains_;
  bool preparing_=false,preparedCycle_=false;
  uint32_t began_=0;
  void abort(unsigned reason){
    guard_.trip(reason);
    gains_.release(true);
    preparing_=false;
  }
 public:
  explicit Runtime(bool holdOnly=false){guard_.session.holdOnly=holdOnly;}
  void stop(unsigned reason){abort(reason);}
  const Supervisor& guard() const {return guard_;}
  bool clean() const {return gains_.clean();}
  bool prepared() const {return gains_.ready();}
  bool fault() const {return guard_.session.error || gains_.fault();}
  bool watchdog(uint32_t now){
    if(fault() || !guard_.watchdog(now) || (preparing_ &&
       (now-guard_.received>=75000 || now-guard_.last.source>=75000 || now-began_>=2000000))){
      abort(40);return false;
    }
    return true;
  }
  // Only the adapter can confirm a register reply. An interrupted write remains dirty.
  void reply(uint32_t now,Op op,unsigned index,bool ok,bool off,int kp,int kd){
    gains_.answer(now,op,index,ok,off,kp,kd);
    if(gains_.fault())abort(41);
  }
  void sample(const Frame& f,uint32_t now,bool powered,bool interlock,const Intent* pulse,
              bool goalsVerified=true){
    if(!watchdog(now))return;
    if(!interlock || (preparing_ && pulse && !pulse->stand)){abort(42);return;}
    guard_.sample(f,now,powered,gains_.ready() && goalsVerified,gains_.clean(),interlock,pulse);
    if(guard_.session.error){abort(43);return;}
    if(guard_.session.phase!=Idle)preparing_=false;
    if(guard_.session.phase==Settling)preparedCycle_=false;
  }
  // Call on every tick, including after an abort. Transactions are only
  // requested with a confirmed off edge. No target is valid on a trip.
  Action consume(uint32_t now,bool powered,Transaction& tx,uint16_t (&raw)[15]){
    tx={};
    if(!watchdog(now) || guard_.session.priorOn!=powered){
      abort(44);
    }else{
      Action a=guard_.consume(now,raw);
      if(a==Action::Trip)abort(45);
      else if(a==Action::Unload){
        gains_.release(false);return a;
      }else if(a==Action::Reference || a==Action::CaptureHold){
        if(gains_.ready()){
          if(a==Action::CaptureHold)preparedCycle_=true;
          if(preparedCycle_)return a;
        }
        abort(46);
      }else if(powered){abort(47);}
      else{
        const Session& s=guard_.session;
        bool candidate=s.entry.result==Aligning || s.entry.result==Settled;
        if(!preparing_ && s.phase==Idle && guard_.restored==s.completed && s.completed<(s.holdOnly?1u:5u) && candidate &&
           gains_.clean() && guard_.seen && guard_.last.stand &&
           now-guard_.last.source<75000 && now-guard_.received<75000){
          preparing_=true;began_=now;
        }
        if(preparing_ && s.entry.result!=Waiting && !candidate)abort(48);
        if(!fault()){
          tx=gains_.next(now,true,preparing_ || s.phase==Starting,true);
          if(!gains_.fault())return Action::Off;
          abort(49);
        }
      }
    }
    if(!powered)tx=gains_.next(now,true,false,false);
    return Action::Trip;
  }
};
} // namespace m2local
