// Host fixture only. Synthetic feedback follows references exactly.
#if !defined(M2_OFFLINE_REPLAY) || defined(ARDUINO) || defined(NDEBUG)
#error Requires native simulated bus and assertions
#endif
#include "m2_test_servo_bus.h"
#include <iostream>

struct Owner {
  MeasuredSeatSession measuredSeat;
  uint32_t t,number=0,acceptedSeq=0,lastCommandUs=0;
  uint32_t stoppedSeq=0,stoppedSourceUs=0,stoppedRxUs=0,stoppedCheckUs=0;
  bool enabled=false,timedOut=false,haveCommand=false;
  unsigned writes=0;
  int route;
  struct { void reset(){} } guard;
  struct { uint32_t invalidPositionMask=0,error[15]{}; } servoReplyDetail;
  explicit Owner(int path,uint32_t origin):t(origin),route(path) {
    resetBus(route==1?posture_candidate::seatRaw:alternate_candidate::seatRaw);
  }

  void tick(int mode,bool lower=false,bool supported=false,bool old=false,uint32_t age=10000) {
    const uint32_t start=(t+=10000u),commandRxUs=start-20,lastStateReadUs=start-100;
    struct { uint32_t sampleUs; } sampledImu{start-200};
    bool got=mode>=0;
    const bool inputsOK=true;
    unsigned servoVoltage[15];
    std::fill_n(servoVoltage,15,80);
    CommandPacket cmd{};
    cmd.mode=mode<0?0:mode;
    if(got)cmd.seq=old?1u:++number;
    cmd.sourceUs=mode==DISARM?0:start-age;
    cmd.target[0]=2;cmd.target[1]=lower;cmd.target[2]=1;
    cmd.target[3]=supported;cmd.target[5]=float(route);
    // Exact archived posture branch. Other modes and hardware I/O excluded.
    #include "seat_branch.inc"
    assert(!got);
    if(enabled){
      assert(measuredSeat.active());
      measuredSeat.send();
      ++writes;
    }
    setTorqueEnable(enabled);
  }
  void reach(unsigned phase) {
    unsigned held=0;
    for(unsigned i=0;i<5000;++i){
      if(measuredSeat.postureStatus()==2)++held;
      tick(POSTURE_CYCLE,held>=1000,measuredSeat.postureStatus()==4);
      assert(!timedOut);
      if(measuredSeat.postureStatus()==phase && (phase!=7 || i==34))return;
    }
    assert(false);
  }
};

#if M2_RENEWAL
#include "m2_renewal_matrix.inc"
#else
int main(){
  for(int route:{1,2})for(uint32_t origin:{0u,0xffff0000u}){
    Owner normal(route,origin);
    normal.reach(5);
    assert(!powered && !normal.timedOut);
    normal.tick(DISARM);
    assert(!normal.measuredSeat.engaged() && !powered);
    const unsigned writes=normal.writes;
    int delta[2]{},joint[2]{};
    for(int k=0;k<2;++k){
      const uint16_t* anchor=k?alternate_candidate::seatRaw:posture_candidate::seatRaw;
      for(int i=0;i<15;++i){
        int error=int(motors[i].fbPos)-int(anchor[i]);
        if(abs(error)>abs(delta[k])){delta[k]=error;joint[k]=MOTOR_IDS[i];}
      }
    }
    // No pose reset between clean releases. Keep an entry refusal visible.
    unsigned cycles=1;
    while(cycles<5){
      normal.tick(POSTURE_CYCLE);
      if(normal.timedOut)break;
      normal.reach(5);
      normal.tick(DISARM);
      assert(!normal.measuredSeat.engaged() && !powered);
      ++cycles;
    }
    std::cout<<"normal "<<route<<" "<<origin<<" "<<writes<<" "<<cycles
             <<" "<<(normal.measuredSeat.lastFailure>>8)<<" "<<joint[0]<<" "<<delta[0]
             <<" "<<joint[1]<<" "<<delta[1]<<"\n";
    for(unsigned phase:{7u,1u,2u,3u,4u})for(int action=0;action<5;action++)
    for(int gap:{0,1,2}){
      Owner o(route,origin);
      o.reach(phase);
      auto& s=o.measuredSeat;
      for(int i=0;i<(phase==7?7:6);++i)o.tick(-1);
      assert(!s.fault());
      o.tick(-1);
      assert(s.fault() && s.recovering() && !powered);
      const unsigned reason=s.lastFailure, initial=o.writes;
      assert((reason>>8)==10 || (reason>>8)==3);
      if(action==4)failRestoreRead=true;
      for(unsigned k=0;k<30 && s.recovering();++k){
        o.tick(action==1 || action==4 ? DISARM:-1);
        assert(s.fault() && !powered && o.writes==initial);
      }
      if(action==4){
        assert(s.recovering());
        failRestoreRead=false;
        for(unsigned i=0;i<14 && s.recovering();++i)o.tick(-1);
      }
      assert(!s.recovering() && s.fault());
      for(auto gain:gains)assert(gain==5);
      if(action>=2)o.tick(DISARM,false,false,action==3);
      const bool cleared=!s.fault();
      assert(!powered && initial==o.writes);
      // One isolated packet, followed by a continued fresh stream. Do not
      // reset motors or change the entry pose after simulated loss.
      o.tick(POSTURE_CYCLE);
      const bool preparing=s.postureStatus()==7;
      assert(!powered && initial==o.writes);
      for(int i=1;i<50;++i)
        o.tick(gap && i%gap==0 ? int(POSTURE_CYCLE) : -1);
      if(!gap)assert(!powered && initial==o.writes);
      if(!M2_STICKY && action>=2 && phase==7 && gap) {
        assert(powered && o.writes>initial);
      }
      if(M2_STICKY || action<2){
        assert(s.fault() && s.lastFailure==reason && !cleared && !preparing);
        assert(!powered && o.writes==initial);
      }
      std::cout<<"fault "<<route<<" "<<origin<<" "<<phase<<" "<<action<<" "
               <<gap<<" "<<cleared<<" "<<preparing<<" "<<o.writes-initial<<" "<<(s.lastFailure>>8)<<"\n";
    }
  }
}
#endif
