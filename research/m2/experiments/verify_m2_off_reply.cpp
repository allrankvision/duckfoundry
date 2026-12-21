#include <cassert>
#include <cstdio>
#include <cstring>
#include <vector>
#include "duck_config.h"
#include "protocol.h"
using atomic_t=int;
#define ATOMIC_INIT(x) x
static void atomic_set(int* p,int value){ *p=value; }
static unsigned now, requests, busShort;
static bool wire;
static int current;
static unsigned axis;
static void emit(unsigned at,const char *dir,const uint8_t *p,size_t n){
  printf("%d %u %u %s ",current,axis,at,dir);
  for(size_t i=0;i<n;i++)printf("%02x",p[i]);
  puts("");
}
static unsigned micros(){return now;}
#define K_USEC(x) x
static void k_sleep(unsigned us){now+=us;}
struct Port {
  struct Byte { unsigned at; uint8_t value; };
  std::vector<Byte> bytes;
  size_t pos=0;
  bool available(){return pos<bytes.size() && now>=bytes[pos].at;}
  uint8_t read(){assert(available());return bytes[pos++].value;}
  void flush(){}
  size_t write(const uint8_t* buf,size_t n){
    if(buf[n-4]==2)++requests;
    if(wire)emit(now,"tx",buf,n);
    return n;
  }
  void reply(unsigned at,uint8_t id,uint8_t value,uint8_t error=0,bool bad=false){
    uint8_t check=uint8_t(~(id+3+error+value));
    uint8_t frame[]={255,255,id,3,error,value,uint8_t(check^bad)};
    for(auto b:frame)bytes.push_back({at,b});
  }
} Serial1;
static int motorIndexById(uint8_t id){
  for(int i=0;i<NUM_MOTORS;i++)if(MOTOR_IDS[i]==id)return i;
  return -1;
}
static void applyMotorFb(int,int,int,int=0){assert(false);}
#include "pinned.h"
// Independent passive review of the injected stream, including bytes
// after the original call returned. No extra polling on the control thread.
static bool singleZero(const Port& port,uint8_t id){
  unsigned n=0;
  for(auto b:port.bytes){
    if(!b.at || b.at>2200)continue;
    const uint8_t expected[]={255,255,id,3,0,0,uint8_t(~(id+3))};
    if(n>=sizeof(expected) || b.value!=expected[n++])return false;
  }
  return n==7;
}
int main(int argc,char**){
  wire=argc>1;
  for(int i=0;i<NUM_MOTORS;++i){
    auto id=MOTOR_IDS[i];
    for(int scenario=0;scenario<16;++scenario){
      current=scenario;
      axis=id;
      now=requests=0;
      if(wire)setTorqueEnable(false);
      Serial1=Port{};
      auto send=[&](unsigned at,uint8_t value){Serial1.reply(at,id,value);};
      switch(scenario){
        case 0: break;
        case 1: send(200,0);break;
        case 2: send(200,1);break;
        case 3: send(200,1);send(280,0);break;
        case 4: send(200,0);send(280,1);break;
        case 5: send(200,0);send(300,1);break;
        case 6: send(1200,1);send(1300,0);break;
        case 7: send(1200,0);send(1300,1);break;
        case 8: Serial1.reply(200,id,0,1);break;
        case 9: Serial1.reply(200,id,0,0,true);break;
        case 10: Serial1.reply(200,MOTOR_IDS[(i+1)%NUM_MOTORS],0);break;
        case 11: send(0,0);break;
        case 12: send(200,0);send(300,0);break;
        case 13: send(200,0);send(2300,1);break;
        case 14: send(1200,0);break;
        case 15: send(200,0);Serial1.reply(300,id,0,1);break;
      }
      bool ok=torque(i,false);
      if(wire){
        for(size_t n=0;n<Serial1.bytes.size();n+=7){
          uint8_t packet[7];
          for(int j=0;j<7;j++)packet[j]=Serial1.bytes[n+j].value;
          emit(Serial1.bytes[n].at,"rx",packet,7);
        }
        continue;
      }
      printf("%u %d %d %u %u %zu %d\n",id,scenario,ok,requests,now,Serial1.pos,singleZero(Serial1,id));
    }
  }
}
