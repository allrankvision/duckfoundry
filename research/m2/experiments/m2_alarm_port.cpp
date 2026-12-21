// Offline only. Pinned yaw01 transmit and trip paths use a fake UART.
// A callback after entry cannot retract a write. No drive receipt.
#include "m2_alarm_word.h"
#include <iostream>
#include <thread>

using m2alarm::Word;
using m2alarm::Evidence;
static Word* edge;
static Evidence* evidence;
static unsigned site;
static uint64_t cycle;
static bool veto;
static bool checkGoal(){
  return edge->room<160>(cycle,1130);
}
#define M2_OBSERVE_TRIP
#include "m2_tx_trip.cpp"

static void pauseAt(unsigned where) {
  if(where!=site)return;
  cycle=uint64_t(edge->load())*160;
  // Suspend the owner while another thread records the alarm.
  std::thread irq([]{evidence->sample<160>(*edge,cycle);});
  irq.join();
}

static void cases(){
  Word zero;
  assert(zero.observe<160>(0).result==Word::Unarmed);
  assert(!zero.publish(0,0) && !zero.publish(0,Word::Stop));
  assert(zero.publish(0,1000) && zero.publish(1000,2000));
  Evidence stale;
  stale.sample<160>(zero,160000);
  Word::Reading view{}; uint64_t at=0;
  assert(!stale.read(view,at) && zero.load()==2000);
  assert(zero.observe<160>(320000,[&]{assert(zero.publish(2000,3000));}).result==Word::Raced);
  assert(zero.load()==(Word::Stop|3000) && !zero.publish(3000,4000));
  Word longPause;
  assert(longPause.publish(0,1000));
  assert(longPause.observe<160>((1ULL<<32)*160).result==Word::Range);
  uint16_t raw[15];std::fill_n(raw,15,2047);
  for(unsigned i=0;i<15;i++){
    motors[i].id=MOTOR_IDS[i];survey.liveVoltage[i]=80;survey.liveTemp[i]=25;
  }
  for(unsigned pos:{0u,1u,3u,4u,5u,6u,7u,8u,9u,10u}) {
    Word w; Evidence log;
    edge=&w;evidence=&log;site=pos;veto=false;
    reset(pos==6?4:pos==7?5:pos==8?1:0);
    assert(w.publish(0,2000));
    cycle=80000;
    if(pos==9 || pos==10)cycle=160*870-(pos==10);
    if(pos==1 || pos==8){site=0;cycle=320000;} // delayed callback
    if(pos==6 || pos==7)site=pos-2;
    uint32_t writes=0;
    bool stuck=false;
    try{check();submit(raw,writes);}catch(const Blocked&){stuck=true;}
    assert(stuck==(pos>=6 && pos<=8));
    const bool prevent=pos==1 || pos==3 || pos==8 || pos==9;
    assert(veto==prevent && Serial1.goals==unsigned(!prevent));
    assert(Serial1.off==unsigned(pos && pos!=6 && pos!=7 && pos!=10));
    assert(writes==unsigned(!prevent && !stuck));
    assert(!busShort && runtime.fault()==bool(pos && pos!=6 && pos!=7 && pos!=10));
    if(site>=3 && site<=5){
      assert(log.read(view,at) && view.result==Word::Due && at==320000 && view.edge==2000);
    }
    std::cout<<pos<<" "<<veto<<" "<<Serial1.goals<<" "<<Serial1.off<<" "<<stuck<<" "<<reason<<"\n";
  }
}

int main(int argc,char** argv){
  if(argc==2 && !strcmp(argv[1],"--cases")){cases();return 0;}
  if(argc!=1)return 1;
  unsigned span;
  while(std::cin>>span) {
    if(!span || span>20001)return 1;
    uint64_t due=uint64_t(span)*160;
    unsigned delayed=0;
    for(unsigned phase=0;phase<100;phase++){
      Word w;Evidence log;
      assert(w.publish(0,span));
      const unsigned lag=(phase+100-span%100)%100;
      const uint64_t wake=due+lag*160;
      if(wake>=16000)log.sample<160>(w,wake-16000);
      assert(w.load()==span);
      log.sample<160>(w,wake);
      log.sample<160>(w,wake+16000);
      Word::Reading view{};uint64_t at=0;
      assert(log.read(view,at) && view.edge==span && view.result==Word::Due && at==wake);
      assert(!w.publish(span,span+100) && w.load()==(Word::Stop|span));
      delayed+=lag!=0;
      Word wire;
      assert(wire.publish(0,span));
      assert(wire.observe<160>(due-1).result==Word::Before);
      assert(wire.observe<160>(due).result==Word::Due);
      assert(wire.observe<160>(wake+16000).result==Word::Stopped);
    }
    Word room;
    assert(room.publish(0,span));
    assert(room.room<160>(0,1130)==(span>1130));
    if(span>1130) {
      assert(room.room<160>(due-1130*160-1,1130));
      assert(!room.room<160>(due-1130*160,1130));
      assert(!room.publish(span,span+1));
    }
    std::cout<<span<<" "<<delayed<<"\n";
  }
  return std::cin.eof()?0:1;
}
