// No board API. Throw to inspect a suspended call, never resume that trial.
#if !defined(M2_OFFLINE_REPLAY) || defined(ARDUINO) || defined(NDEBUG)
#error Offline assertions required
#endif
#include <algorithm>
#include <cassert>
#include <cstdint>
#include <cstdio>
#include <cstring>
#include <new>
static int motorsMu;
constexpr int K_FOREVER=0;
#ifdef M2_OBSERVE_TRIP
static void pauseAt(unsigned site);
static void k_mutex_lock(int*,int){pauseAt(3);}
#else
static void k_mutex_lock(int*,int){}
#endif
static void k_mutex_unlock(int*){}
struct Motor {uint8_t id;uint16_t desPos;float desAngleDeg;} motors[15];
struct Blocked {};
struct Port {
  unsigned stall=0, goals=0, off=0, accept=113;
  bool releasing=false;
  size_t write(const uint8_t* data,size_t n){
    releasing=n==8;
#ifdef M2_OBSERVE_TRIP
    pauseAt(releasing?1:4);
#endif
    if(releasing){
      assert(data[5]==40 && data[6]==0);
      ++off;
      if(stall==1)throw Blocked{};
      return stall==3 ? 7:8;
    }
    assert(n==113 && data[5]==42);
    ++goals;
    if(stall==4)throw Blocked{};
    return accept;
  }
  void flush(){
#ifdef M2_OBSERVE_TRIP
    pauseAt(releasing?2:5);
#endif
    if(stall==(releasing?2u:5u))throw Blocked{};
  }
} Serial1;
struct {unsigned flags=1,servoMask=32767,overruns=0,seq=42;} s;
struct {unsigned liveVoltage[15],liveTemp[15];} survey;
static unsigned pairValid,begin;
static bool valid=true;
static bool probeHealthy(){return true;}
static bool bridgeSessionReady(){return true;}
static bool pendingStop(){return false;}
static uint32_t micros(){return 100;}
struct {bool timely(uint32_t){return true;}} session;
#include "pinned_trip.h"

static void reset(unsigned stall){
  runtime.~Runtime();
  new(&runtime) Runtime(false);
  Serial1=Port{};Serial1.stall=stall;
  reason=busShort=0;phase=2;drive=true;offChannel=15;
  s.servoMask=pairValid=32767;
  std::fill_n(words,40,0);
}
#ifndef M2_OBSERVE_TRIP
int main(){
  for(unsigned i=0;i<15;++i){
    motors[i].id=MOTOR_IDS[i];survey.liveVoltage[i]=80;survey.liveTemp[i]=25;
  }
  unsigned blocked=0,latched=0,recorded=0,shorts=0;
  for(unsigned stall=0;stall<4;++stall)
    for(unsigned i=0;i<15;++i)for(unsigned mask=1;mask<=3;++mask){
      reset(stall);
      if(mask&1)s.servoMask^=1u<<i;
      if(mask&2)pairValid^=1u<<i;
      bool stuck=false;
      try{check();}catch(const Blocked&){stuck=true;}
      assert(stuck==(stall==1||stall==2));
      assert(reason==51 && Serial1.off==1 && !Serial1.goals);
      bool saved=!stuck||EARLY;
      assert(runtime.fault()==saved && (phase==8)==saved && drive==stuck);
      assert(words[35]==(saved?((mask&1?32u:0u)|(mask&2?512u:0u)):0u));
      assert(words[36]==(saved?42u:0u) && busShort==unsigned(stall==3));
      if(stuck){++blocked;latched+=runtime.fault();recorded+=words[36]==42;}
    }
  uint16_t raw[15];std::fill_n(raw,15,2047);
  for(unsigned n=0;n<=113;++n){
    reset(0);Serial1.accept=n;
    uint32_t writes=0;
    check();submit(raw,writes);
    assert(writes==1 && Serial1.goals==1 && reason==(n<113?57u:0u));
    assert(runtime.fault()==(n<113) && Serial1.off==unsigned(n<113));
    shorts+=n<113;
  }
  for(unsigned stall:{4u,5u}){
    reset(stall);uint32_t writes=0;
    try{submit(raw,writes);assert(false);}catch(const Blocked&){}
    assert(!reason && !runtime.fault() && !Serial1.off && !writes && drive);
  }
  std::printf("early=%d blocked=%u latched=%u recorded=%u short=%u goal_stalls=2\n",
              EARLY,blocked,latched,recorded,shorts);
}
#endif
