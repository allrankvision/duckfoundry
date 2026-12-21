// Host-only UART. The scheduler knows response origins, the reader does not.
#if defined(ARDUINO) || defined(NDEBUG)
#error "Offline assertions required"
#endif
#include <algorithm>
#include <cassert>
#include <cstdio>
#include <cstring>
#include <vector>
#include "duck_config.h"
#include "protocol.h"
using atomic_t=int;
#define ATOMIC_INIT(x) x
static void atomic_set(int* p,int value){*p=value;}
static uint32_t now,busShort=1,initialWrites=0,reason=16,words[40];
static bool drive;
static uint32_t micros(){return now;}
#define K_USEC(x) x
static unsigned wakeDelay,wakePoll;
static void k_sleep(uint32_t us){now+=us; if(wakePoll && !--wakePoll)now+=wakeDelay;}
static_assert(SERVO_BAUD==1000000 && SERVO_REPLY_US==6000);
enum class Op {None,VerifyOff,SetLive,ReadLive,RestoreAndRead};
struct Transaction {Op op;uint8_t channel,kp,kd;};
static struct {
  bool ok=false;
  bool fault(){return true;}
  void reply(unsigned,Op,unsigned,bool valid,bool off,int p,int d){
    ok=valid && off && p==5 && d==10;
  }
} runtime;
static uint16_t preload[15],anchor[15];
Motor motors[15];
static void output(uint16_t*,uint32_t&){assert(false);}
static void trip(unsigned code){assert(code==54);}
static int motorIndexById(uint8_t id){
  for(int i=0;i<15;i++)if(MOTOR_IDS[i]==id)return i;
  return -1;
}
static void applyMotorFb(int,int,int,int=0){assert(false);}
enum Case {Clean,OldOff,OldThenOn,OnThenOld,OldGain,OldThenBad,BadThenOld,
           Duplicate,Missing,Retry,RetryBoth,Restore,RestoreRetry,RestoreLost,NextTick,End};
struct Port {
  struct Byte {uint32_t at;uint8_t v;};
  std::vector<Byte> rx;
  size_t pos=0;
  unsigned axis=0,scenario=0,reads=0,torques=0,gains=0;
  uint8_t kp=5;
  bool retryTick=false;
#ifdef M2_CONTINUOUS
  int carry=0;
  unsigned delay=0;
#endif
  bool available(){return pos<rx.size() && int32_t(now-rx[pos].at)>=0;}
  uint8_t read(){assert(available());return rx[pos++].v;}
  void flush(){}
  void reply(unsigned delay,uint8_t id,int len,int v){
    int sum=id+len+2+v+(len==2?10:0);
    uint8_t p[]={255,255,id,uint8_t(len+2),0,uint8_t(v),10,0};
    p[len+5]=uint8_t(~sum);
    assert(rx.empty() || int32_t(now+delay-rx.back().at)>=10);
    for(int j=0;j<len+6;j++)rx.push_back({now+delay+10u*j,p[j]});
  }
  size_t write(const uint8_t* p,size_t n){
    // Ideal 8N1 serialization. No OS jitter, no waiting for unrelated work.
    now+=10*n;
    const auto* q=p+(p[2]==255);
    unsigned id=q[2],addr=q[5],len=q[6];
    if(q[4]==3){
      if(id==254){assert(addr==ADDR_TORQUE && q[6]==0);return n;}
      assert(addr==ADDR_TEMP_KP && q[6]==5 && q[7]==10);
      kp=5;return n;
    }
    assert(q[4]==2 && ((addr==40 && len==1)||(addr==50 && len==2)));
    ++reads;
    bool focus=id==MOTOR_IDS[axis];
    unsigned attempt=focus?(len==1?++torques:++gains):0;
#ifdef M2_CONTINUOUS
    if(carry && focus && len==1){
      if(attempt==1)reply(delay,id,1,0);
      else if(carry==2)reply(350,id,1,1);
      else if(carry==3)reply(100,id,1,0);
      return n;
    }
#endif
    if(focus && len==1){
      if(scenario==OldOff || scenario==OldThenOn){
        reply(100,id,1,0);
        if(scenario==OldThenOn)reply(300,id,1,1);
        return n;
      }
      if(scenario==OnThenOld){
        reply(60,id,1,1);reply(130,id,1,0);return n;
      }
      if(scenario==Missing || ((scenario==RetryBoth || scenario==RestoreRetry)
                               && attempt%2==1))return n;
    }
    if(focus && len==2){
      if(scenario==OldGain || scenario==OldThenBad || scenario==Duplicate){
        reply(100,id,2,5);
        if(scenario!=OldGain)reply(350,id,2,scenario==Duplicate?5:24);
        return n;
      }
      if(scenario==BadThenOld){
        reply(100,id,2,24);reply(350,id,2,5);return n;
      }
      if((scenario==NextTick && !retryTick) || scenario==RestoreLost || ((scenario==Retry || scenario==RetryBoth ||
          scenario==RestoreRetry) && attempt%2==1))return n;
    }
    reply(100,id,len,len==1?0:kp);
    return n;
  }
} Serial1;
#include "pinned.h"

#ifndef M2_CONTINUOUS
int main(){
  std::vector<Port::Byte> clean;
  uint32_t cleanEnd=0;
  for(unsigned axis=0;axis<15;++axis){
    for(unsigned c=Clean;c<End;++c){
      if(c>=Restore && axis==14)continue;
      sweep=0;now=0;lastScan=lastSeq=0;sweepShort=0;
      bool accepted=false,single=true;
      uint32_t elapsed=0,requests=0;
      for(unsigned i=0;i<(c==NextTick?2u:c>=Restore?1u:15u);i++){
        Serial1=Port{};
        Serial1.axis=axis;Serial1.scenario=c;Serial1.retryTick=i!=0;
        now=i*10000+1000;
        auto start=now;
        setTorqueEnable(false);
        if(c>=Restore){
          Serial1.kp=24;
          uint32_t writes=0;
          torque((axis+1)%15,false);
          runtime.ok=false;
          serviceGain({Op::RestoreAndRead,uint8_t(axis),5,10},writes,1);
          accepted=runtime.ok;
          if(c==NextTick && !i)assert(!accepted && Serial1.kp==24);
        }else{
          accepted=auditRecovery(1,true,i+1);
        }
        if(i==axis || c>=Restore){
          elapsed=std::max(elapsed,now-start);requests+=Serial1.reads;
          if(c==Clean){clean=Serial1.rx;cleanEnd=now;}
          if(c==OldOff || c==OldGain){
            assert(now==cleanEnd && clean.size()==Serial1.rx.size());
            for(size_t j=0;j<clean.size();j++)
              assert(clean[j].at==Serial1.rx[j].at && clean[j].v==Serial1.rx[j].v);
          }
          // Retrospective evidence only. Include late scheduled bytes.
          single=Serial1.rx.size()==15 && Serial1.pos==15 && requests==2;
        }
      }
      printf("%u %u %d %u %u %d\n",axis,c,accepted,elapsed,requests,single);
    }
  }
}
#else
// Keep the RX queue intact across the tick boundary. All times are MCU us.
int main(){
  for(unsigned axis=0;axis<15;++axis){
    for(unsigned wrap : {0u,1u}){
      const uint32_t origin=wrap?UINT32_MAX-5000:1000;
      for(unsigned delay : {9500u,10100u,11040u,11041u}){
        for(int kind : {1,2,3}){
          if(kind==2 && delay!=10100)continue;
          if(kind==3 && delay!=9500)continue;
          Serial1=Port{};
          Serial1.axis=axis;Serial1.carry=kind;Serial1.delay=delay;
          now=origin;
          setTorqueEnable(false);
          assert(!torque(axis,false) && Serial1.pos==0);
          now=origin+10000;
          setTorqueEnable(false);
          bool accepted=torque(axis,false);
          printf("carry %u %u %d %u %d %zu %u\n",axis,wrap,kind,delay,
                 accepted,Serial1.pos,now-origin-10000);
        }
      }
    }
    // Even a single extra microsecond on the first poll changes the result
    // when the caller insists on ending a full window at an exact instant.
    for(unsigned poll : {1u,11u})for(unsigned late : {0u,1u,50u}){
      Serial1=Port{};Serial1.axis=axis;now=0;wakeDelay=late;wakePoll=poll;
      bool ok=torque(axis,false);
      printf("wake %u %u %u %d %u\n",axis,poll,late,ok,now);
    }
    if(axis==14)continue;
    for(int adjacent=0;adjacent<2;++adjacent){
      Serial1=Port{};Serial1.axis=axis;Serial1.kp=24;
      now=0;setTorqueEnable(false);
      if(adjacent)assert(torque((axis+1)%15,false));
      uint32_t writes=0;
      runtime.ok=false;
      serviceGain({Op::RestoreAndRead,uint8_t(axis),5,10},writes,1);
      assert(runtime.ok && Serial1.kp==5);
      printf("restore %u %d %u\n",axis,adjacent,now);
    }
  }
}
#endif
