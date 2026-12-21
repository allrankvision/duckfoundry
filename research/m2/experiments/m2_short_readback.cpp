// No transport. Only register read requests allowed by the mock.
#if defined(ARDUINO) || defined(NDEBUG) || !defined(M2_OFFLINE_REPLAY)
#error host assertions required
#endif
#include <cassert>
#include <cstdio>
#include <cstring>
#include <numeric>
#include <vector>
#include "duck_config.h"
#include "protocol.h"
using atomic_t=int;
#define ATOMIC_INIT(x) x
#define K_USEC(x) x
static void atomic_set(int* p,int x){*p=x;}
static uint32_t now;
static uint32_t micros(){return now;}
static void k_sleep(uint32_t us){now+=us;}
static_assert(SERVO_BAUD==1000000 && SERVO_REPLY_US==6000 && ADDR_GOAL_POS==42);
static uint16_t anchor[15];
static int motorIndexById(uint8_t id){
  for(int i=0;i<15;i++)if(MOTOR_IDS[i]==id)return i;
  return -1;
}
static unsigned feedbackCalls;
static void applyMotorFb(int,int,int,int=0){++feedbackCalls;}
enum Case {Clean,Residual,Speed,WrongPos,Alarm,BadChecksum,WrongId,Partial,Duplicate,
           Echo,Missing,ShortTx,StaleOnly,StaleThenReal,LateOnly,End};
struct Port {
  struct Byte {uint32_t at;uint8_t value;};
  std::vector<Byte> rx;
  size_t pos=0;
  Case which=Clean;
  int axis=0;
  bool available(){return pos<rx.size() && int32_t(now-rx[pos].at)>=0;}
  uint8_t read(){assert(available());return rx[pos++].value;}
  void flush(){}
  void enqueue(const uint8_t* p,size_t n,unsigned delay){
    for(size_t j=0;j<n;++j) rx.push_back({now+delay+10u*unsigned(j),p[j]});
  }
  void reply(Case c,int len,unsigned delay){
    unsigned v=anchor[axis]+(c==WrongPos);
    uint8_t f[]={255,255,MOTOR_IDS[(axis+(c==WrongId))%15],uint8_t(len+2),
      uint8_t(c==Alarm),uint8_t(v),uint8_t(v>>8),uint8_t(c==Residual?52:0),
      uint8_t(c==Residual),0,uint8_t(c==Speed),0};
    f[5+len]=uint8_t(~std::accumulate(f+2,f+5+len,0))^(c==BadChecksum);
    enqueue(f,len+6-(c==Partial),delay);
  }
  size_t write(const uint8_t* p,size_t n){
    assert(n==8 || (n==9 && p[0]==255));
    p+=n-8;
    assert(p[0]==255 && p[1]==255 && p[2]==MOTOR_IDS[axis]);
    assert(p[3]==4 && p[4]==2 && (p[5]==42 || p[5]==50) && (p[6]==6 || p[6]==2));
    assert(std::accumulate(p+2,p+8,0)%256==255);
    now+=n*10;
    if(which==Missing)return n;
    if(which==Echo)enqueue(p,8,10);
    // The simulated origin is unknown to the parser. For StaleOnly the current
    // register is nonzero, its response is lost and only a prior match arrives.
    const Case current=(which==StaleOnly || which==StaleThenReal)?Residual:which;
    if(which==StaleOnly || which==StaleThenReal)reply(Clean,p[6],100);
    else reply(current,p[6],which==LateOnly?1600:100);
    if(which==Duplicate)reply(Clean,p[6],400);
    if(which==StaleThenReal)reply(current,p[6],400);
    return n-(which==ShortTx);
  }
} Serial1;
struct Probe {
  bool active=false,match=false;
  unsigned count=0;
  int axis=0;
  void record(const uint8_t* f,uint8_t checksum){
    ++count;
    match=f[2]==MOTOR_IDS[axis] && f[3]==8 && !f[4] && f[11]==checksum &&
      f[5]+256*f[6]==anchor[axis] && !f[7] && !f[8] && !f[9] && !f[10];
  }
} probe;
#include "pinned.inc"

// One entire first-attempt window, no fallback. Fail closed on extra bytes.
static bool candidate(int i,uint32_t source){
  if(collectingStateReplies || settingsWindow || observingBoot ||
     micros()-source>=75000 || Serial1.available() || servoParserFlag)return false;
  probe={true,false,0,i};
  const auto before=busShort;
  const auto start=micros();
  const auto pos=Serial1.pos;
  uint8_t data[]={42,6};
  scsWriteBuf(MOTOR_IDS[i],2,data,2,true);
  Serial1.flush();
  auto sent=micros();
  while(micros()-sent<1500){parseServoRx();k_sleep(100);}
  parseServoRx();
  probe.active=false;
  return micros()-sent==1500 && micros()-start<=20000 && micros()-source<75000 &&
    busShort==before && probe.count==1 && probe.match && !servoParserFlag &&
    Serial1.pos-pos==12;
}
static void setup(int i,Case c){
  Serial1=Port{};
  Serial1.axis=i;
  Serial1.which=c;
  resetServoParser();
  feedbackCalls=0;
  busShort=0;
  anchor[i]=uint16_t(2047+17*i);
}
int main(){
  int rejected=0,stale=0,leak=0,baseline=0;
  for(int i=0;i<15;++i){
    setup(i,Residual);
    auto t=now;
    assert(sameGoal(i) && now-t==290);++baseline;
    setup(i,Clean);
    bool seen=false;
    readRegister(MOTOR_IDS[i],42,6,seen,1);
    assert(!seen && feedbackCalls==1);
    for(int j=Clean;j<End;++j){
      setup(i,Case(j));
      now=0xffffff00u;
      bool ok=candidate(i,now);
      assert(!feedbackCalls && now-0xffffff00u==1590);
      if(j==Clean || j==StaleOnly){assert(ok);stale+=j==StaleOnly;}
      else {assert(!ok);++rejected;}
      if(j==LateOnly){
        // Next gain query drains before the delayed response starts.
        // Its own reply is missing. readRegister uses the normal parser.
        Serial1.which=Missing;
        uint8_t kp=0,kd=0;
        assert(!readServoGains(MOTOR_IDS[i],kp,kd,ADDR_TEMP_KP,1));
        assert(feedbackCalls==1);++leak;
      }
    }
    // Control: a complete late frame already queued before drain is removed.
    setup(i,LateOnly);
    assert(!candidate(i,now));
    now+=300;
    drainServoRx();
    parseServoRx();
    assert(!feedbackCalls);
    for(unsigned age:{73409u,73410u,75000u}){
      setup(i,Clean);assert(candidate(i,now-age)==(age==73409u));
    }
  }
  // Counterfactual one-shot sweep sharing a single fresh source.
  auto sweep=now;
  for(int i=0;i<15;++i){
    setup(i,Clean);
    assert(candidate(i,sweep));
  }
  unsigned sweepUs=now-sweep;
  assert(sweepUs>20000 && sweepUs<75000);
  // Archived gain sequencer with ideal success for unrelated transactions.
  Gains gains;
  uint32_t preload=0,first=0,last=0;
  int checks=0;
  for(int k=0;k<43;++k){
    now=10000*k;
    auto tx=gains.next(now,true,true,true);
    assert(tx.op!=Op::None);
    if(tx.op==Op::VerifyOff && tx.channel==14)preload=now;
    if(tx.op==Op::SetLive || (tx.op==Op::ReadLive && tx.channel==13)){
      int i=tx.op==Op::SetLive?tx.channel:14;
      assert(i==checks++);
      setup(i,Clean);
      assert(candidate(i,now));
      if(!i)first=now;
      last=now;
    }
    gains.answer(now,tx.op,tx.channel,true,true,tx.kp,tx.kd);
  }
  assert(gains.ready() && checks==15);
  printf(R"({"axes":%d,"baseline_residual_accepted":%d,"invalid_rejected":%d,"stale_only_accepted":%d,"late_feedback_dispatch":%d,"original_us":290,"candidate_us":1590,"sweep_us":%u,"first_to_last_us":%u,"preload_tick_to_last_us":%u})",
         checks,baseline,rejected,stale,leak,sweepUs,last-first,last-preload);
}
