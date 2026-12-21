#pragma once
#include "m2_fifo_peek.h"

// RAM benchmark only. Each call processes exactly one private 113-byte packet.
// Caller owns scratch, ring, packet and result independently, outside any IRQ.
// No queue shared with a driver. The result is invalid until status == Done.
namespace m2tx {
enum Status : uint32_t {Incomplete, BadInput, Setup, Clock, Inspect, Consume, Done};
struct Timing {
  uint32_t status, start, chunk, guarded, count, baseline, elapsed[113];
};

static_assert(sizeof(Timing)==119*sizeof(uint32_t));

template<class Queue,class Ticks>
Status measure(Queue& q,Scratch& scratch,const uint8_t (&packet)[113],
               unsigned start,unsigned chunk,bool guarded,Ticks ticks,Timing& r){
  r={};
  r.start=start;r.chunk=chunk;r.guarded=guarded;
  auto finish=[&](Status code){r.status=code;return code;};
  if(start>=1024 || (chunk!=1 && chunk!=8))return finish(BadInput);
  q.init();
  // Advance both cursors together, without modifying queue internals.
  for(unsigned left=start;left;){
    const unsigned n=left<113?left:113;
    if(q.put(packet,n)!=n || q.get(nullptr,n)!=n)return finish(Setup);
    left-=n;
  }
  if(q.size() || q.put(packet,113)!=113 || q.size()!=113)return finish(Setup);
  m2restart::Submission s{};
  uint16_t target[15];
  for(unsigned j=0;j<15;++j)target[j]=2001+5*j;
  Goal goal(s,target);
  uint64_t previous=ticks();
  const uint64_t baseline=ticks();
  if(baseline<previous || baseline-previous>UINT32_MAX)return finish(Clock);
  r.baseline=uint32_t(baseline-previous);
  previous=baseline;
  bool advanced=false;
  for(unsigned pos=0;pos<113;){
    uint8_t slice[8],drained[8];
    const uint64_t begin=ticks();
    const auto remaining=q.size();
    const unsigned n=remaining<8?remaining:8;
    bool ok=guarded ? inspect(goal,s,scratch,remaining,slice,n,
        [&](uint8_t* buf,size_t len){return q.peek(buf,len);})
      : n && q.peek(slice,n)==n;
    const uint64_t end=ticks();
    if(begin<previous || end<begin || end-begin>UINT32_MAX)return finish(Clock);
    previous=end;
    advanced|=end>begin;
    if(!ok || remaining!=113-pos || memcmp(packet+pos,slice,n))return finish(Inspect);
    const unsigned accepted=chunk<n?chunk:n;
    if(q.get(drained,accepted)!=accepted || memcmp(drained,slice,accepted) ||
       (guarded && !goal.advance(accepted,n)))return finish(Consume);
    r.elapsed[r.count++]=uint32_t(end-begin);
    pos+=accepted;
  }
  if(q.size() || r.count!=(chunk==1?113u:15u))return finish(Consume);
  return finish(advanced?Done:Clock);
}
}
