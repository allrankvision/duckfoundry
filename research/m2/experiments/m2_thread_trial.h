#pragma once
// Shared synthetic M2R1 envelope and host test rendezvous.
#include "m2_thread_guard.h"
#include "m2_guard_inbox.h"
#include <type_traits>
#include <array>
#include <cassert>
#include <iostream>
#include <thread>
#include <vector>
#ifdef NDEBUG
#error Assertions required
#endif
using namespace m2restart;
using Packet=std::array<uint8_t,64>;
static Context at(uint64_t t) { return {t,{1,0,true},true,true}; }
[[maybe_unused]] static void waitFor(std::atomic<unsigned>& gate,unsigned n) {
  while(gate.load()!=n) std::this_thread::yield();
}
template<class Gate=ThreadGuard> struct Trial {
  Gate g;
  Ticket ticket{{},at(0).link,{}};
  template<class... Args> explicit Trial(uint64_t t,Args... args):g(args...) {
    ticket.request.bytes[0]=2;
    assert(g.offer([t]{return at(t);},true,2999,t,[](Id& i){i.bytes[0]=1;return true;},ticket.incarnation));
    assert(g.approve(at(t),ticket));
  }
  Packet packet(uint32_t n,uint32_t f,uint32_t s) const {
    Packet p{};
    memcpy(p.data(),"M2R1",4);
    memcpy(p.data()+4,ticket.incarnation.bytes,16);
    memcpy(p.data()+20,ticket.request.bytes,16);
    const uint32_t words[]={1,0,n,f,s,1,remoteUs};
    for(unsigned i=0;i<7;i++)
      for(unsigned j=0;j<4;j++) p[36+4*i+j]=uint8_t(words[i]>>(8*j));
    return p;
  }
};

struct Message {uint64_t rx; uint32_t cmd,frame,source;};
struct Row {uint64_t sample,check; std::vector<Message> batch;};
static int parse(uint64_t& first,std::array<Row,64>& rows) {
  if(!(std::cin>>first))return 1;
  uint64_t prior=first;
  for(auto& r:rows) {
    uint64_t start,pick;
    unsigned count;
    if(!(std::cin>>start>>pick>>r.sample>>r.check>>count) || count>64 ||
       prior>start || start>pick || pick>r.sample || r.sample>r.check)return 1;
    r.batch.resize(count);
    for(auto& m:r.batch) {
      if(!(std::cin>>m.rx>>m.cmd>>m.frame>>m.source) || !m.cmd || prior>m.rx || m.rx>pick)return 1;
      prior=m.rx;
    }
    prior=r.check;
  }
  std::cin>>std::ws;
  if(!std::cin.eof())return 1;
  return 0;
}
