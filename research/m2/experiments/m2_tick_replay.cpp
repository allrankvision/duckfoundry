// Replay archived timing only. Synthetic M2R1 identity and permission,
// never emit a packet, drive hardware, or infer physical power state.
#ifndef M2_OFFLINE_REPLAY
#error Host replay only
#endif
#include "m2_restart_guard.h"
#include <iostream>
using namespace m2restart;

struct Trial {
  Guard guard;
  Context x{0,{1,0,true},true,true};
  Ticket permit{{},x.link,{}};
  bool begin(uint64_t sample) {
    x.now=sample;
    permit.request.bytes[0]=2;
    return guard.offer(x,true,2999,sample,[](Id& i){i.bytes[0]=1;return true;},
                       permit.incarnation) && guard.approve(x,permit);
  }
  bool receive(uint64_t stamp,uint32_t cmd,uint32_t frame,uint32_t sample) {
    x.now=stamp;
    uint8_t p[64]{};
    memcpy(p,"M2R1",4);
    memcpy(p+4,permit.incarnation.bytes,16);
    memcpy(p+20,permit.request.bytes,16);
    const uint32_t words[]={x.link.session,x.link.reconnects,cmd,frame,sample,1,remoteUs};
    for(unsigned i=0;i<7;i++)
      for(unsigned j=0;j<4;j++) p[36+4*i+j]=uint8_t(words[i]>>(8*j));
    return guard.receive(x,p,sizeof p);
  }
  int stopped(const char* phase,uint32_t tick) {
    if(!guard.retired() || guard.pending() || guard.finish(x)) return 2;
    std::cout<<phase<<" "<<tick<<" "<<unsigned(guard.reason())<<"\n";
    return 0;
  }
};

// Replay every write in lock order, even after the first refusal, to
// verify that later traffic cannot silently restart the retired owner.
static int batches(bool deadlines) {
  Trial t;
  uint64_t prior;
  if(!(std::cin>>prior) || !t.begin(prior)) return 1;
  unsigned stopped=0, blocked=0, checks=0;
  const char *phase="end";
  Reason reason=Reason::None;
  auto observe=[&](const char *stage,unsigned tick) {
    if(!t.guard.retired()) return !stopped;
    if(!stopped) { stopped=tick; phase=stage; reason=t.guard.reason(); }
    return reason==t.guard.reason() && !t.guard.pending();
  };
  for(unsigned tick=3000;tick<=3063;++tick) {
    uint64_t start,picked,sample,check;
    unsigned count;
    if(!(std::cin>>start>>picked>>sample>>check>>count) || count>64 ||
       prior>start || start>picked || picked>sample || sample>check) return 1;
    uint32_t cmd=0,frame=0,source=0;
    for(unsigned i=0;i<count;++i) {
      uint64_t rx;
      if(!(std::cin>>rx>>cmd>>frame>>source) || prior>rx || rx>picked || !cmd) return 1;
      prior=rx;
      if(stopped) ++blocked;
      bool ok=t.receive(rx,cmd,frame,source);
      if(!observe("receive",tick) || ok==bool(stopped)) return 2;
    }
    t.x.now=sample;
    Pulse out{};
    bool active=t.guard.take(t.x,tick,sample,out);
    if(!observe("sample",tick)) return 2;
    if(stopped) {
      if(active || out.number || out.frame || out.sourceUs) return 2;
    } else if(out.number!=cmd || out.frame!=frame || out.sourceUs!=source) return 2;
    t.x.now=check;
    if(active || stopped) {
      uint64_t expiry=0;
      bool finished=t.guard.finish(t.x,deadlines ? &expiry : nullptr);
      if(deadlines) {
        if(finished!=(expiry>check) || (!finished && expiry)) return 2;
        if(finished) std::cout<<tick<<" "<<check<<" "<<expiry<<"\n";
      }
      if(!observe("finish",tick) || finished==bool(stopped)) return 2;
      if(stopped && tick>stopped) ++checks;
    }
    prior=check;
  }
  std::cin>>std::ws;
  if(!std::cin.eof()) return 1;
  std::cout<<phase<<" "<<(stopped ? stopped : 3063)<<" "<<unsigned(reason)
           <<" "<<blocked<<" "<<checks<<"\n";
  return 0;
}

#include "m2_handoff_replay.h"
#include "m2_observed_replay.h"

int main(int argc,char** argv) {
  if(argc==2 && !strcmp(argv[1],"--observed")) return observedReplay();
  if(argc==2 && !strcmp(argv[1],"--handoffs")) return handoffs();
  if(argc==2 && !strcmp(argv[1],"--batches")) return batches(false);
  if(argc==2 && !strcmp(argv[1],"--deadlines")) return batches(true);
  if(argc!=1) return 1;
  Trial t;
  uint64_t prior;
  if(!(std::cin>>prior) || !t.begin(prior)) return 1;
  unsigned tick=2999;
  uint64_t start,picked,sample,check,rx;
  uint32_t cmd,frame,source;
  while(std::cin>>start>>picked>>sample>>check>>rx>>cmd>>frame>>source){
    ++tick;
    if(prior>start || start>picked || picked>sample || sample>check ||
       (cmd && (prior>rx || rx>picked)) || (!cmd && (rx || frame || source))) return 1;
    if(cmd && !t.receive(rx,cmd,frame,source)) return t.stopped("receive",tick);
    // In this serialized fixture the lock has selected a packet but the
    // current sample is available only later. Never backdate authorization.
    t.x.now=sample;
    Pulse out{};
    bool active=t.guard.take(t.x,tick,sample,out);
    if(t.guard.retired()) return t.stopped("sample",tick);
    if(out.number!=cmd || out.frame!=frame || out.sourceUs!=source) return 2;
    t.x.now=check;
    if(active && !t.guard.finish(t.x)) return t.stopped("finish",tick);
    prior=check;
  }
  if(!std::cin.eof() || tick!=3063) return 1;
  std::cout<<"end "<<tick<<" 0\n";
}
