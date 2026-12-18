// Bus emulator for the exact Arduino adapter. No hardware connection.
#include <cassert>
#include <cstdio>
#include <cstdlib>
#include <algorithm>
#include <cstdint>
#include "m2_local_runtime.h"
static bool holdOnlyBuild=true,pending=false,on=false,changed=false;
static int injection=0;
static unsigned goals=0,edges=0;
static uint32_t t=0,buildTag=123,busShort=0;
struct CommandPacket {uint32_t seq,sourceUs,mode;float target[15];};
CommandPacket latest{};
struct StatePacket {uint32_t seq,sampleUs,imuUs,flags,servoMask,overruns,periodUs;
  int16_t acc[3],gyro[3];float angle[15];};
struct {
  uint32_t alarms,mismatch;
  uint8_t liveVoltage[15],liveTemp[15];
  void reset(){
    memset(liveVoltage,79,sizeof liveVoltage);
    memset(liveTemp,31,sizeof liveTemp);
  }
} survey{};
struct InitSurvey{InitSurvey(){survey.reset();}} initSurvey;
int pairValid=32767,commandMu=0,motorsMu=0;
constexpr int POSTURE_CYCLE=7,DISARM=0,K_FOREVER=0,ADDR_TORQUE=40,ADDR_GOAL_POS=42,ADDR_TEMP_KP=50;
using atomic_t=int;
void atomic_set(int* v,int y){*v=y;}
int atomic_get(int* v){return *v;}
void k_mutex_lock(int*,int){}
void k_mutex_unlock(int*){}
void k_sleep(unsigned d){t+=d;}
#define K_USEC(x) (x)
struct {void flush(){}} Serial1;
struct Motor {int fbPos,desPos;float desAngleDeg;};
static Motor motors[15];
static uint8_t MOTOR_IDS[15],kp[15];
bool probeHealthy(){return true;}
bool bridgeSessionReady(){return true;}
uint32_t micros(){return t;}
int hostWord(int lo,int hi){return lo+256*hi;}
void scsWriteBuf(int i,int,const uint8_t* bytes,int,bool){
  assert(!on && i<14 && bytes[0]==50 && bytes[2]==10);
  kp[i]=bytes[1];
}
void setTorqueEnable(bool x){
  if(x){
    assert(!on && goals>=2);
    const int expected[]={24,24,21,24,21,24,24,21,24,21,24,24,5,24,5};
    for(int j=0;j<15;++j)assert(motors[j].desPos==motors[j].fbPos && kp[j]==expected[j]);
    ++edges;
  }
  on=x;
}
void syncWriteGoalsFromDesPos(){
  ++goals;
  for(auto m:motors)if(m.fbPos!=m.desPos)changed=true;
}
void writeSingleGoalRaw(uint8_t j,uint16_t pos){
  assert(!on && motors[j].fbPos==pos);
  motors[j].desPos=pos;
}
bool readServoByte(int,int,uint8_t& value,int){
  value=on;return !(on && injection==3);
}
bool readServoGains(int i,uint8_t& a,uint8_t& b,int addr,int){
  int v=motors[i].desPos+(injection==1);
  a=addr==42?v%256:kp[i];b=addr==42?v/256:10;
  return !(injection==2 && kp[i]==24);
}
#include "m2_local_bus.h"
int main(int argc,char** argv){
  assert(argc==2);injection=atoi(argv[1]);
  StatePacket f{};CommandPacket cmd{};
  for(auto& a:f.acc)assert(scanf("%hd",&a)==1);
  for(auto& a:f.gyro)assert(scanf("%hd",&a)==1);
  for(int j=0;j<15;++j){
    assert(scanf("%f",&f.angle[j])==1);
    motors[j].fbPos=2047-lrintf(f.angle[j]/m2local::tick);
    MOTOR_IDS[j]=j; kp[j]=5;
  }
  cmd.target[1]=1;cmd.mode=7;
  f.servoMask=32767;f.periodUs=10000;
  uint32_t writes=0;
  for(int i=1;i<=620;++i){
    t=10000*i;f.seq=i;f.sampleUs=t;f.imuUs=t-5000;
    f.flags=0xe1|(on?2:0);
    cmd.seq=i;cmd.sourceUs=t;
    bool pulse=i%2 && !(injection==4 && i>=118);
    if(injection==5 && on){cmd.mode=0;pulse=true;}
    survey.reset();
    if(injection==6 && on)survey.liveVoltage[8]=74;
    if(injection==7 && on)survey.liveTemp[5]=45;
    if(injection==8 && on)++f.overruns;
    duckbus::step(f,true,pulse,cmd,writes);
  }
  printf("case %d phase %u code %u enable %u goals %u verified %u restored %u\n",
         injection,duckbus::phase,duckbus::reason,edges,goals,duckbus::words[7],duckbus::words[11]);
  assert(!on && !changed && duckbus::readResult(14)==1);
  for(auto v:kp)assert(v==5);
  if(injection>=6){
    assert(duckbus::reason==51 && duckbus::readResult(36));
    assert(duckbus::readResult(35)==(injection==6?1024:injection==7?4096:64));
    if(injection==6)assert(duckbus::readResult(32)==74 && duckbus::readResult(37)==8 &&
                           duckbus::readResult(38)==74 && duckbus::readResult(34)==duckbus::readResult(36));
    if(injection==7)assert(duckbus::readResult(39)>>8==45);
  }
  if(!injection)assert(duckbus::phase==5 && edges==1 && duckbus::words[7]>=15);
  else assert(duckbus::phase==8 && edges==(injection>2));
}
