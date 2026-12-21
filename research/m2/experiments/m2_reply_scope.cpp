// Diag01 response dispatch. No device libraries, external ports or action output.
#if !defined(M2_OFFLINE_REPLAY) || defined(ARDUINO) || defined(NDEBUG)
#error host assertions required
#endif
#include <cassert>
#include <cstdio>
#include <cstdlib>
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
static bool probeFault;
static int motorsMu,K_FOREVER;
static void k_mutex_lock(int*,int){}
static void k_mutex_unlock(int*){}
Motor motors[15];
static uint16_t anchor[15];
using Bytes=std::vector<uint8_t>;
struct Port {
  Bytes rx,pending,echo;
  size_t pos=0;
  uint32_t start=0;
  bool available(){return pos<rx.size() && now>=start+10*pos;}
  uint8_t read(){assert(available());return rx[pos++];}
  void flush(){}
  size_t write(const uint8_t *p,size_t n){
    const uint8_t* q=p+(p[2]==255);
    assert(std::accumulate(q+2,p+n,0)%256==255);
    if(q[4]==3){
      assert(n==13 && q[5]==42);
      echo.assign(p,p+n);
      return n;
    }
    assert(q[4]==2 && ((q[5]==40 && q[6]==1) || ((q[5]==42 || q[5]==50) && q[6]==2)));
    now+=10*n;
    rx.swap(pending);pending.clear();pos=0;start=now+100;
    return n;
  }
} Serial1;
#include "pinned.inc"
static_assert(PRESENT_LEN==7 && SERVO_PROTECTION_REG_LEN==11 && ADDR_GOAL_POS==42);
static Bytes packet(int i,Bytes data,uint8_t code=0){
  Bytes p={255,255,MOTOR_IDS[i],uint8_t(data.size()+2),code};
  p.insert(p.end(),data.begin(),data.end());
  p.push_back(uint8_t(~std::accumulate(p.begin()+2,p.end(),0)));
  return p;
}
static Bytes full(int i,int pos=2047,int code=0,int status=0){
  return packet(i,{uint8_t(pos),uint8_t(pos>>8),0,0,0,0,81,25,0,uint8_t(status)},code);
}
static void inject(const Bytes& b){
  Serial1.rx=b;Serial1.pos=0;Serial1.start=now;now+=10*b.size();
  parseServoRx();
}
static void start(){
  Serial1=Port{};resetServoParser();survey={};replyIssues=0;
  beginStateRead();
}
// Other IDs close the window after the target packets, before full-mask exit.
static bool finish(int i,bool alarm,bool issue){
  for(int j=0;j<15;++j)if(j!=i)inject(full(j));
  collectingStateReplies=false;
  bool healthy=probeHealthy();
  StatePacket s{};s.seq=1;surveyTick(s);
  assert(bool(survey.alarms)==alarm && bool(replyIssues)==issue);
  return healthy;
}
static bool gain(int i,Bytes frame,int expected){
  Serial1.pending=frame;
  uint8_t kp=0,kd=0;
  return readServoGains(MOTOR_IDS[i],kp,kd,ADDR_TEMP_KP,2) && (kp+256*kd)==expected;
}
int main(int argc,char** argv){
  assert(argc==16);
  int hits=0,echoHits=0,flipHits=0,flipBlocked=0;
  for(int i=0;i<15;++i){
    motors[i].id=MOTOR_IDS[i];anchor[i]=atoi(argv[i+1]);
  }
  for(int i=0;i<15;++i){
    const auto bit=1u<<i;
    start();inject(full(i,2011));assert(finish(i,false,false));
    assert(motors[i].fbPos==2011);
    start();inject(full(i));inject(full(i,2011));assert(finish(i,false,true));
    assert(motors[i].fbPos==2011 && (replyWindow.duplicateFull&bit));
    start();inject(full(i,2047,0,1));inject(full(i));assert(!finish(i,false,true));
    assert(abnormalStateReply && replyWindow.statusOr[i]==1);
    start();inject(full(i,2047,1));inject(full(i));assert(!finish(i,true,true));
    start();inject(full(i,4096));assert(!finish(i,false,true));
    assert(servoReplyDetail.invalidPositionMask&bit);
    auto bad=full(i);bad.back()^=1;
    start();inject(bad);assert(!finish(i,false,true));
    start();inject(bad);inject(full(i));assert(!finish(i,false,true));
    for(int n:{0,1,2,6,7,11}){
      start();inject(packet(i,Bytes(n,0)));assert(!(servoRxMask&bit));
      inject(full(i));assert(!finish(i,false,true));
    }
    start();inject(packet(i,{42,2},2));inject(full(i));assert(!finish(i,true,true));
    // Real 2-byte checks share the same untagged reply type.
    const int live=i==12?5:(i==2||i==4||i==7||i==9)?21:24;
    const int a=anchor[i];
    auto goal=packet(i,{uint8_t(a),uint8_t(a>>8)});
    for(int kp:{5,live}){
      Serial1.pending=packet(i,{uint8_t(kp),10});
      assert(!sameGoal(i)); // historical pose
      assert(!gain(i,goal,kp+2560));
      anchor[i]=kp+2560;
      Serial1.pending=packet(i,{uint8_t(kp),10});
      assert(sameGoal(i)); // synthetic equal payload
      assert(gain(i,packet(i,{uint8_t(kp),10}),kp+2560));
      anchor[i]=a;
    }
    Serial1.pending=goal;assert(sameGoal(i));
    for(bool on:{false,true}){
      Serial1.pending=packet(i,{uint8_t(on)});assert(torque(i,on));
      Serial1.pending=goal;assert(!torque(i,on));
      Serial1.pending=packet(i,{uint8_t(on)},1);assert(!torque(i,on));
    }
    for(auto b:{packet(i,{}),packet(i,{0}),packet(i,{42,2},2),bad,full(i),
                packet((i+1)%15,{5,10}),packet(i,{5,10},1)}){
      assert(!gain(i,b,2565));
    }
    // Both fit before the first successful return only if parsed together.
    // Two-byte first attempt polls at 100 us, first frame complete at +170.
    auto old=packet(i,{5,10}),conflict=packet(i,{24,10});
    old.insert(old.end(),conflict.begin(),conflict.end());
    assert(gain(i,old,2565)); // second frame incomplete at +200
    assert(Serial1.available()==false && Serial1.pos<Serial1.rx.size());
    now+=100; drainServoRx();
    // A valid delayed two-byte reply outside a request also updates boot PD.
    servoPdMask=0;inject(goal);assert(servoPdMask&bit);
    // A late 10-byte reply is ignored outside state collection.
    motors[i].fbPos=3000;inject(full(i,2000));assert(motors[i].fbPos==3000);
    // One corrupted length byte 12->8 can reuse voltage as prefix checksum.
    // Search synthetic positions with ordinary voltage and zero velocity/load.
    for(int q=0;q<=4095;++q){
      auto b=full(i,q);b[3]^=4;
      motors[i].fbPos=5000;resetServoParser();inject(b);
      if(motors[i].fbPos==q){
        ++flipHits;
        start();inject(b);inject(full(i));assert(!finish(i,false,true));
        assert(servoReplyDetail.unexpectedLengthMask&bit);++flipBlocked;
      }
    }
    resetServoParser();
    for(int q=0;q<=4095;++q){
      writeSingleGoalRaw(MOTOR_IDS[i],q);
      motors[i].fbPos=5000;inject(Serial1.echo);
      if(motors[i].fbPos!=5000){
        ++echoHits;
        assert(motors[i].fbPos==42+256*(q&255));
        if(q==a)++hits;
      }
    }
  }
  assert(flipBlocked==flipHits);
  printf(R"({"axes":15,"clean_duplicate_health":15,"status_then_clean_blocked_without_survey_alarm":15,"same_id_matching_old_goal":15,"same_id_matching_torque":30,"historical_cross_matches":0,"synthetic_length_flip_cache":%d,"synthetic_single_echo_cache":%d,"prep_pose_echo_decodable":%d})",flipHits,echoHits,hits);
}
