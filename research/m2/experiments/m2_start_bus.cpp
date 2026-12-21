// Host simulation only. No UART, hardware or firmware build path.
// Feed prevalidated rows from m2_start_pairs. One fresh process per branch.
#if !defined(M2_OFFLINE_REPLAY) || defined(ARDUINO) || defined(NDEBUG)
#error "Requires host replay with assertions"
#endif
#include <cassert>
#include <iostream>
#include <string>
#include "m2_local_runtime.h"

static constexpr bool holdOnlyBuild=false;
static constexpr int POSTURE_CYCLE=7, DISARM=0, K_FOREVER=0;
static constexpr int ADDR_TORQUE=40, ADDR_GOAL_POS=42, ADDR_TEMP_KP=50;
static constexpr unsigned buildTag=1;
struct CommandPacket {uint32_t seq,sourceUs,mode;float target[15];};
struct StatePacket {
  uint32_t seq,sampleUs,imuUs,flags,servoMask,overruns,periodUs;
  int16_t acc[3],gyro[3];
  float angle[15];
};
static CommandPacket latest{};
static bool pending=false;
static struct {
  unsigned alarms=0,mismatch=0;
  uint8_t liveVoltage[15]{},liveTemp[15]{};
} survey;
static int pairValid=32767,commandMu,motorsMu;
using atomic_t=int;
void atomic_set(int* v,int y){*v=y;}
int atomic_get(int* v){return *v;}
void k_mutex_lock(int*,int){}
void k_mutex_unlock(int*){}
static uint32_t nowUs,busShort;
void k_sleep(unsigned d){nowUs+=d;}
#define K_USEC(x) (x)
static struct {void flush(){}} Serial1;
static struct {int fbPos,desPos;float desAngleDeg;} motors[15];
static uint8_t MOTOR_IDS[15],kp[15];
bool probeHealthy(){return true;}
bool bridgeSessionReady(){return true;}
uint32_t micros(){return nowUs;}
int hostWord(int lo,int hi){return lo+256*hi;}

static std::string mode;
static bool power;
static unsigned restoreWrites,checks;
static bool auditing;
static void shortWrite(){
  ++busShort;
  checks=0;
}
static unsigned edges,offCalls,goals,seenOff,restored;
void scsWriteBuf(int i,int,const uint8_t* bytes,int,bool){
  assert(!power && i<14 && bytes[0]==50 && bytes[2]==10);
  if(edges){
    ++restoreWrites;
    if(mode=="short_gain" && restoreWrites==5){shortWrite();return;}
  }
  kp[i]=bytes[1];
}
void setTorqueEnable(bool x){
  if(x){
    assert(!power && !edges && goals==2);
    const int expected[]={24,24,21,24,21,24,24,21,24,21,24,24,5,24,5};
    for(int j=0;j<15;++j)assert(motors[j].desPos==motors[j].fbPos && kp[j]==expected[j]);
    ++edges;
  }else if(edges){
    ++offCalls;
    if(mode=="drop_all" || (mode=="drop_pair" && offCalls<=2) || (mode=="drop_first" && offCalls==1))return;
    if(mode=="short_stuck" || (mode.find("short")==0 && mode!="short_gain" && offCalls==1))
      shortWrite();
    if(mode=="short_power")return;
  }
  power=x;
}
void syncWriteGoalsFromDesPos(){
  assert(!edges || (mode=="fresh" && power && !offCalls));
  ++goals;
}
void writeSingleGoalRaw(uint8_t i,uint16_t pos){
  assert(!edges && motors[i].fbPos==pos);
  motors[i].desPos=pos;
}
bool readServoByte(int i,int addr,uint8_t& value,int){
  assert(addr==ADDR_TORQUE);
  if(offCalls && mode=="missing" && i==14)return false;
  if(auditing && mode=="short_missing" && i==14)return false;
  value=power;
  if(offCalls && !power)seenOff|=1u<<i;
  return true;
}
bool readServoGains(int i,uint8_t& a,uint8_t& b,int addr,int){
  int v=motors[i].desPos;
  a=addr==42?v%256:kp[i];b=addr==42?v/256:10;
  if(offCalls && addr==ADDR_TEMP_KP){
    assert(!power);
    if(auditing){
      if(mode=="short_bad" && i==14){a=24;return true;}
      if(mode=="short_late" && i==14 && busShort==1){shortWrite();return true;}
      if(kp[i]==5)checks|=1u<<i;
    }
    if(kp[i]!=5)return true;
    if(mode=="bad_gain" && i==0){a=24;return true;}
    if(!auditing)restored|=1u<<i;
  }
  return true;
}
#include "m2_local_bus.h"

int main(int argc,char** argv){
  if(argc!=3 && argc!=4)return 2;
  const bool detail=argc==4;
  const unsigned horizon=detail?std::stoul(argv[3]):30;
  const uint32_t target=std::stoul(argv[1]);
  mode=argv[2];
  if(mode!="normal" && mode!="drop_first" && mode!="drop_all" && mode!="short"
     && mode!="missing" && mode!="bad_gain" && mode!="stall"
     && mode!="drop_pair" && mode!="fresh" && mode!="short_late"
     && mode!="short_bad" && mode!="short_missing" && mode!="short_stuck"
     && mode!="short_gain" && mode!="short_power")return 2;
  for(int i=0;i<15;++i){
    MOTOR_IDS[i]=i;kp[i]=5;survey.liveVoltage[i]=79;survey.liveTemp[i]=31;
  }
  StatePacket f{};
  uint32_t writes=0,prev=0,timeAtEdge=0,atTrip=0,atSeal=0,callsAtTrip=0;
  bool sealed=false;
  uint32_t lastSeq=0;
  bool started=false;
  while(std::cin>>f.seq>>f.sampleUs>>f.imuUs){
    if(started && f.seq-lastSeq!=1)return 3;
    lastSeq=f.seq;started=true;
    for(auto& a:f.acc)if(!(std::cin>>a))return 3;
    for(auto& g:f.gyro)if(!(std::cin>>g))return 3;
    for(int j=0;j<15;++j){
      if(!(std::cin>>f.angle[j]))return 3;
      motors[j].fbPos=2047-lrintf(f.angle[j]/m2local::tick);
    }
    f.periodUs=prev?f.sampleUs-prev:10000;prev=f.sampleUs;
    nowUs=f.sampleUs;f.servoMask=32767;f.flags=0xe1|(duckbus::drive?2:0);
    CommandPacket cmd{f.seq,nowUs,POSTURE_CYCLE,{}};
    // Synthetic accepted intent at each tick from 70 idle intervals
    // plus 43 preparation operations before the candidate edge.
    cmd.target[0]=buildTag;cmd.target[1]=1.f;
    auditing=duckbus::reason && duckbus::runtime.clean() &&
             !duckbus::drive && duckbus::offChannel==15;
    duckbus::step(f,true,f.seq+113>=target,cmd,writes);
    if(f.seq<target)assert(!edges);
    if(f.seq==target){
      if(!edges){std::cout<<"deferred "<<duckbus::reason<<"\n";return 0;}
      assert(power && duckbus::drive);
      timeAtEdge=nowUs;
      if(mode=="stall")break;
    }
    if(f.seq>target){
      if(mode=="fresh"){
        assert(!duckbus::reason && duckbus::drive && power && goals==3 && !offCalls);
        std::cout<<"reference\n";return 0;
      }
      assert(duckbus::reason==16 && !duckbus::drive && edges==1);
      if(f.seq==target+1){atTrip=nowUs;callsAtTrip=offCalls;}
      if(duckbus::done && !sealed){sealed=true;atSeal=nowUs;}
      assert(bool(duckbus::readResult(40))==duckbus::done);
      if(duckbus::done)assert(!power && seenOff==32767 && restored==16383);
      if(f.seq==target+horizon)break;
    }
  }
  if(!edges || (mode!="stall" && f.seq!=target+horizon))return 4;
  std::cout<<duckbus::reason<<' '<<callsAtTrip<<' '<<offCalls<<' '<<power<<' '
           <<seenOff<<' '<<restored<<' '<<duckbus::done<<' '
           <<(mode=="stall"?0:atTrip-timeAtEdge)<<' '<<(sealed?atSeal-atTrip:0)<<' '
           <<duckbus::words[9]<<' '<<duckbus::words[11]<<' '<<duckbus::words[20];
  if(detail)std::cout<<' '<<restoreWrites<<' '<<checks;
  std::cout<<'\n';
}
