#pragma once
#include "m2_local_supervisor.h"

namespace m2local {
// Schedule one bounded operation per control tick. The device adapter owns the
// UART. A write by itself is never evidence of gain restoration or torque off.
enum class Op { None, VerifyOff, SetLive, ReadLive, RestoreAndRead };
struct Transaction {
  Op op;
  uint8_t channel, kp, kd;
};
class Gains {
  uint16_t dirty_=0;
  unsigned step_=0,next_=0;
  bool preparing_=false,undo_=false,latched_=false;
  Transaction outstanding_{};
  uint32_t issued_=0;
 public:
  bool fault() const {return latched_;}
  bool clean() const {return !dirty_ && !undo_ && !preparing_ && outstanding_.op==Op::None;}
  bool ready() const {return !fault() && !undo_ && preparing_ && step_==43 && dirty_==0x3fff;}
  void release(bool abnormal){
    preparing_=false; step_=0;
    undo_=dirty_!=0;latched_|=abnormal;
    outstanding_={};
  }
  Transaction next(uint32_t now,bool torqueOff,bool prepare,bool fresh){
    if(outstanding_.op!=Op::None){release(true);return {};}
    if(!torqueOff){
      if(!ready() || !fresh)release(true);
      return {};
    }
    if(!fresh || (preparing_ && !prepare))release(true);
    issued_=now;
    if(undo_){
      for(unsigned n=0;n<14;++n){
        unsigned j=next_;
        next_=(next_+1)%14;
        if(dirty_&(1u<<j))return outstanding_={Op::RestoreAndRead,uint8_t(j),5,10};
      }
      return {};
    }
    if(!prepare || fault() || ready())return {};
    preparing_=true;
    if(step_<15)return outstanding_={Op::VerifyOff,uint8_t(step_),5,10};
    uint8_t j=(step_-15)/2;
    bool write=(step_-15)%2==0;
    if(write)dirty_|=uint16_t(1u<<j); // A lost acknowledgment still requires rollback.
    // Head yaw (ID 32) has little load. Retain its verified idle gain.
    // Use the same temporary pitch gain on both hips and both ankles.
    // These channels can change by a tick even at a constant stand goal.
    bool pitch=j==2 || j==7 || j==4 || j==9;
    return outstanding_={write?Op::SetLive:Op::ReadLive,j,uint8_t(j==12?5:pitch?21:24),10};
  }
  void answer(uint32_t now,Op op,unsigned channel,bool ok,bool torqueOff,int kp,int kd){
    Transaction t=outstanding_;
    outstanding_={};
    if(op==Op::None || op!=t.op || t.channel!=channel || !ok || !torqueOff ||
       now-issued_>20000 || (op!=Op::SetLive && (kp!=t.kp || kd!=t.kd))){
      release(true);return;
    }
    if(op==Op::RestoreAndRead){
      dirty_&=~uint16_t(1u<<channel);
      undo_=dirty_!=0;
    }else ++step_;
  }
};
} // namespace m2local
